//+------------------------------------------------------------------+
//| ThanosBridge.mq5 - read-only telemetry bridge, protocol thanos.mt5/1
//|
//| Sends account, symbol, position, order, quote, bar, tick and depth
//| data from this terminal to the local THANOS backend. Each request is
//| signed (signature v2) with HMAC-SHA256 using a per-terminal key that
//| an administrator issues; it covers key id, time, nonce and body hash.
//|
//| This Expert Advisor never trades. It contains no OrderSend,
//| OrderSendAsync, CTrade or position/order modification call, and the
//| protocol has no order message. The backend can only ask for more
//| read-only data (bars, ticks, symbol, depth).
//|
//| Setup (see docs/MT5_BRIDGE_PROTOCOL.md):
//|  1. Tools > Options > Expert Advisors > "Allow WebRequest for listed
//|     URL": add the backend origin, e.g. http://127.0.0.1:8000
//|  2. Issue a key for InpTerminalId (POST /api/v1/security/mt5/keys).
//|     Attach to any chart and set InpUrl, InpKeyId and InpSecret.
//|  3. Pair the terminal as an authenticated operator.
//|
//| Times: MT5 bar and tick times are broker server time. They are sent
//| as UTC using the current server offset (TimeTradeServer - TimeGMT).
//| Historical bars from before a daylight-saving change can be off by
//| one hour; the payload says which offset was used.
//+------------------------------------------------------------------+
#property copyright "THANOS AI"
#property version   "2.00"
#property description "Read-only THANOS telemetry bridge. Never trades."

input string InpUrl          = "http://127.0.0.1:8000/api/v1/trading/mt5/bridge";
input string InpKeyId        = "";          // v2 key id from POST /api/v1/security/mt5/keys
input string InpSecret       = "";          // v2 key secret shown once at issue; never printed
input string InpTerminalId   = "mt5-main";  // letters, digits, _ . : - (max 64)
input string InpSymbols      = "";          // comma list; empty = Market Watch
input int    InpTimerSeconds = 5;           // heartbeat, account, quotes
input int    InpSymbolsEvery = 120;         // symbol metadata every N seconds
input int    InpTimeoutMs    = 5000;

string g_session = "";
long   g_seq     = 0;
datetime g_last_symbols = 0;
bool   g_ok      = false;
datetime g_wait_until = 0;  // back-off while the terminal is not paired

//+------------------------------------------------------------------+
//| SHA-256 and HMAC-SHA256                                          |
//+------------------------------------------------------------------+
bool Sha256(const uchar &data[], uchar &out[])
  {
   uchar nokey[];
   return CryptEncode(CRYPT_HASH_SHA256, data, nokey, out) == 32;
  }

void Utf8(const string s, uchar &out[])
  {
   int n = StringToCharArray(s, out, 0, WHOLE_ARRAY, CP_UTF8);
   // StringToCharArray appends a terminating zero; it is not signed or sent
   if(n > 0 && out[n - 1] == 0)
      ArrayResize(out, n - 1);
  }

string Hex(const uchar &b[])
  {
   string s = "";
   for(int i = 0; i < ArraySize(b); i++)
      s += StringFormat("%02x", b[i]);
   return s;
  }

string HmacSha256Hex(const string secret, const uchar &msg[])
  {
   uchar key[];
   Utf8(secret, key);
   if(ArraySize(key) > 64)
     {
      uchar hk[];
      if(!Sha256(key, hk))
         return "";
      ArrayFree(key);
      ArrayCopy(key, hk);
     }
   uchar k0[64];
   for(int i = 0; i < 64; i++)
      k0[i] = (i < ArraySize(key)) ? key[i] : 0;

   int m = ArraySize(msg);
   uchar inner[];
   ArrayResize(inner, 64 + m);
   for(int i = 0; i < 64; i++)
      inner[i] = (uchar)(k0[i] ^ 0x36);
   for(int i = 0; i < m; i++)
      inner[64 + i] = msg[i];
   uchar ih[];
   if(!Sha256(inner, ih))
      return "";

   uchar outer[];
   ArrayResize(outer, 64 + 32);
   for(int i = 0; i < 64; i++)
      outer[i] = (uchar)(k0[i] ^ 0x5c);
   for(int i = 0; i < 32; i++)
      outer[64 + i] = ih[i];
   uchar oh[];
   if(!Sha256(outer, oh))
      return "";
   return Hex(oh);
  }

ulong g_nonce_counter = 0;

// Unique per request. Uniqueness, not secrecy, is what the server checks.
string Nonce()
  {
   g_nonce_counter++;
   uchar seed[];
   Utf8(InpTerminalId + ":" + IntegerToString((long)GetMicrosecondCount()) + ":" +
        IntegerToString((long)g_nonce_counter) + ":" + IntegerToString(MathRand()), seed);
   uchar h[];
   if(!Sha256(seed, h))
      return IntegerToString((long)GetMicrosecondCount()) + IntegerToString((long)g_nonce_counter);
   return StringSubstr(Hex(h), 0, 32);
  }

//+------------------------------------------------------------------+
//| JSON helpers                                                     |
//+------------------------------------------------------------------+
string JStr(const string s)
  {
   string o = "\"";
   int n = StringLen(s);
   for(int i = 0; i < n; i++)
     {
      ushort c = StringGetCharacter(s, i);
      if(c == '"')
         o += "\\\"";
      else
         if(c == '\\')
            o += "\\\\";
         else
            if(c < 0x20)
               o += StringFormat("\\u%04x", c);
            else
               o += ShortToString(c);
     }
   return o + "\"";
  }

string JNum(const double v, const int digits = 10)
  {
   if(!MathIsValidNumber(v))
      return "null";
   return DoubleToString(v, digits);
  }

string JBool(const bool v) { return v ? "true" : "false"; }

// A property the terminal cannot report is null, never zero.
string SymD(const string sym, const ENUM_SYMBOL_INFO_DOUBLE p)
  {
   double v;
   if(!SymbolInfoDouble(sym, p, v))
      return "null";
   return JNum(v);
  }

string SymI(const string sym, const ENUM_SYMBOL_INFO_INTEGER p)
  {
   long v;
   if(!SymbolInfoInteger(sym, p, v))
      return "null";
   return IntegerToString(v);
  }

string SymS(const string sym, const ENUM_SYMBOL_INFO_STRING p)
  {
   string v;
   if(!SymbolInfoString(sym, p, v))
      return "null";
   return JStr(v);
  }

long ServerOffsetSeconds()
  {
   long off = (long)(TimeTradeServer() - TimeGMT());
   // brokers use whole quarter hours; the rounding removes timer jitter
   return (long)(MathRound(off / 900.0) * 900);
  }

long NowMs() { return (long)TimeGMT() * 1000 + (long)(GetTickCount() % 1000); }

//+------------------------------------------------------------------+
//| Transport                                                        |
//+------------------------------------------------------------------+
string Envelope(const string kind, const string payload, const string correlation)
  {
   g_seq++;
   string e = "{\"protocol\":\"thanos.mt5/1\"";
   e += ",\"terminal_id\":" + JStr(InpTerminalId);
   e += ",\"session_id\":" + JStr(g_session);
   e += ",\"message_id\":" + JStr(g_session + "-" + IntegerToString(g_seq));
   e += ",\"seq\":" + IntegerToString(g_seq);
   e += ",\"kind\":" + JStr(kind);
   e += ",\"sent_at_ms\":" + IntegerToString(NowMs());
   if(correlation != "")
      e += ",\"correlation_id\":" + JStr(correlation);
   e += ",\"payload\":" + payload + "}";
   return e;
  }

bool Post(const string kind, const string payload, string &reply, const string correlation = "")
  {
   uchar body[];
   Utf8(Envelope(kind, payload, correlation), body);
   // Protocol v2 (Phase 14): the signature covers the key id, a timestamp,
   // a one-time nonce and the SHA-256 of the body, so a captured request
   // cannot be replayed and a key works only for the terminal it was issued to.
   uchar bh[];
   if(!Sha256(body, bh))
     {
      Print("ThanosBridge: hashing failed");
      return false;
     }
   string ts = IntegerToString((long)TimeGMT());
   string nonce = Nonce();
   uchar msg[];
   Utf8("v2\n" + InpKeyId + "\n" + ts + "\n" + nonce + "\n" + Hex(bh), msg);
   string sig = HmacSha256Hex(InpSecret, msg);
   if(sig == "")
     {
      Print("ThanosBridge: signing failed");
      return false;
     }
   string headers = "Content-Type: application/json\r\nX-Thanos-Signature: v2 kid=" + InpKeyId +
                    ",ts=" + ts + ",nonce=" + nonce + ",sig=" + sig + "\r\n";
   uchar result[];
   string rh;
   ResetLastError();
   int code = WebRequest("POST", InpUrl, headers, InpTimeoutMs, body, result, rh);
   if(code == -1)
     {
      int err = GetLastError();
      if(err == 4014)
         Print("ThanosBridge: add the backend URL to the WebRequest allow list");
      else
         PrintFormat("ThanosBridge: WebRequest error %d", err);
      return false;
     }
   reply = CharArrayToString(result, 0, WHOLE_ARRAY, CP_UTF8);
   if(code != 200)
     {
      // structured error from the backend; the secret is never logged
      PrintFormat("ThanosBridge: %s refused (%d): %s", kind, code, StringSubstr(reply, 0, 200));
      return false;
     }
   return true;
  }

//+------------------------------------------------------------------+
//| Payloads                                                         |
//+------------------------------------------------------------------+
string HelloPayload()
  {
   string p = "{";
   p += "\"build\":" + IntegerToString(TerminalInfoInteger(TERMINAL_BUILD));
   p += ",\"name\":" + JStr(TerminalInfoString(TERMINAL_NAME));
   p += ",\"company\":" + JStr(TerminalInfoString(TERMINAL_COMPANY));
   p += ",\"connected\":" + JBool(TerminalInfoInteger(TERMINAL_CONNECTED) != 0);
   p += ",\"trade_allowed\":" + JBool(TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) != 0);
   uchar path[];
   Utf8(TerminalInfoString(TERMINAL_PATH), path);
   p += ",\"path_hash\":" + JStr(StringSubstr(HmacSha256Hex(InpSecret, path), 0, 32));
   p += ",\"ea\":\"ThanosBridge/1.00\",\"read_only\":true}";
   return p;
  }

string AccountPayload()
  {
   if(TerminalInfoInteger(TERMINAL_CONNECTED) == 0)
      return "{\"connected\":false}";  // every account field is unavailable
   uchar login[];
   Utf8(IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN)), login);
   string mode = "real";
   long tm = AccountInfoInteger(ACCOUNT_TRADE_MODE);
   if(tm == ACCOUNT_TRADE_MODE_DEMO)
      mode = "demo";
   else
      if(tm == ACCOUNT_TRADE_MODE_CONTEST)
         mode = "contest";
   string p = "{";
   // the login is keyed with the secret so the number itself is not sent
   p += "\"login_hash\":" + JStr(StringSubstr(HmacSha256Hex(InpSecret, login), 0, 32));
   p += ",\"server\":" + JStr(AccountInfoString(ACCOUNT_SERVER));
   p += ",\"company\":" + JStr(AccountInfoString(ACCOUNT_COMPANY));
   p += ",\"currency\":" + JStr(AccountInfoString(ACCOUNT_CURRENCY));
   p += ",\"leverage\":" + IntegerToString(AccountInfoInteger(ACCOUNT_LEVERAGE));
   p += ",\"balance\":" + JNum(AccountInfoDouble(ACCOUNT_BALANCE), 2);
   p += ",\"equity\":" + JNum(AccountInfoDouble(ACCOUNT_EQUITY), 2);
   p += ",\"margin\":" + JNum(AccountInfoDouble(ACCOUNT_MARGIN), 2);
   p += ",\"free_margin\":" + JNum(AccountInfoDouble(ACCOUNT_MARGIN_FREE), 2);
   double ml = AccountInfoDouble(ACCOUNT_MARGIN_LEVEL);
   // MT5 reports 0 when no margin is used: that is "not applicable", not 0 %
   p += ",\"margin_level\":" + (AccountInfoDouble(ACCOUNT_MARGIN) > 0 ? JNum(ml, 2) : "null");
   p += ",\"trade_mode\":" + JStr(mode);
   p += ",\"trade_allowed\":" + JBool(AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) != 0);
   p += "}";
   return p;
  }

int SymbolList(string &out[])
  {
   ArrayResize(out, 0);
   if(InpSymbols != "")
     {
      string parts[];
      int n = StringSplit(InpSymbols, ',', parts);
      int k = 0;
      for(int i = 0; i < n; i++)
        {
         string s = parts[i];
         StringTrimLeft(s);
         StringTrimRight(s);
         if(s == "")
            continue;
         ArrayResize(out, k + 1);
         out[k++] = s;
        }
      return k;
     }
   int total = MathMin(SymbolsTotal(true), 200);
   ArrayResize(out, total);
   for(int i = 0; i < total; i++)
      out[i] = SymbolName(i, true);
   return total;
  }

string SymbolItem(const string s)
  {
   string trade_mode = "unknown";
   long tm;
   if(SymbolInfoInteger(s, SYMBOL_TRADE_MODE, tm))
     {
      if(tm == SYMBOL_TRADE_MODE_DISABLED)
         trade_mode = "disabled";
      else
         if(tm == SYMBOL_TRADE_MODE_CLOSEONLY)
            trade_mode = "close_only";
         else
            if(tm == SYMBOL_TRADE_MODE_FULL)
               trade_mode = "full";
            else
               trade_mode = "limited";
     }
   string i = "{\"symbol\":" + JStr(s);
   i += ",\"digits\":" + SymI(s, SYMBOL_DIGITS);
   i += ",\"point\":" + SymD(s, SYMBOL_POINT);
   i += ",\"tick_size\":" + SymD(s, SYMBOL_TRADE_TICK_SIZE);
   i += ",\"tick_value\":" + SymD(s, SYMBOL_TRADE_TICK_VALUE);
   i += ",\"contract_size\":" + SymD(s, SYMBOL_TRADE_CONTRACT_SIZE);
   i += ",\"volume_min\":" + SymD(s, SYMBOL_VOLUME_MIN);
   i += ",\"volume_max\":" + SymD(s, SYMBOL_VOLUME_MAX);
   i += ",\"volume_step\":" + SymD(s, SYMBOL_VOLUME_STEP);
   i += ",\"stops_level\":" + SymI(s, SYMBOL_TRADE_STOPS_LEVEL);
   i += ",\"freeze_level\":" + SymI(s, SYMBOL_TRADE_FREEZE_LEVEL);
   double mi;
   // initial margin for one lot, from the terminal's own calculator
   string margin = "null";
   double ask;
   if(SymbolInfoDouble(s, SYMBOL_ASK, ask) && ask > 0 &&
      OrderCalcMargin(ORDER_TYPE_BUY, s, 1.0, ask, mi))
      margin = JNum(mi, 2);
   i += ",\"margin_initial\":" + margin;
   i += ",\"currency_base\":" + SymS(s, SYMBOL_CURRENCY_BASE);
   i += ",\"currency_profit\":" + SymS(s, SYMBOL_CURRENCY_PROFIT);
   i += ",\"currency_margin\":" + SymS(s, SYMBOL_CURRENCY_MARGIN);
   i += ",\"trade_mode\":" + JStr(trade_mode);
   i += ",\"spread\":" + SymI(s, SYMBOL_SPREAD);
   long fl;
   i += ",\"spread_float\":" + (SymbolInfoInteger(s, SYMBOL_SPREAD_FLOAT, fl) ? JBool(fl != 0) : "null");
   return i + "}";
  }

string SymbolsPayload()
  {
   string syms[];
   int n = SymbolList(syms);
   string p = "{\"items\":[";
   for(int k = 0; k < n; k++)
     {
      if(k > 0)
         p += ",";
      p += SymbolItem(syms[k]);
     }
   return p + "]}";
  }

string QuotesPayload()
  {
   string syms[];
   int n = SymbolList(syms);
   long off = ServerOffsetSeconds();
   string p = "{\"time_basis\":\"utc\",\"server_utc_offset_s\":" + IntegerToString(off) + ",\"items\":[";
   int k = 0;
   for(int j = 0; j < n; j++)
     {
      MqlTick t;
      if(!SymbolInfoTick(syms[j], t) || t.time_msc == 0)
         continue;  // no quote: the symbol is left out, not sent as zero
      if(k++ > 0)
         p += ",";
      p += "{\"symbol\":" + JStr(syms[j]);
      p += ",\"bid\":" + (t.bid > 0 ? JNum(t.bid) : "null");
      p += ",\"ask\":" + (t.ask > 0 ? JNum(t.ask) : "null");
      p += ",\"time_ms\":" + IntegerToString(t.time_msc - off * 1000) + "}";
     }
   return p + "]}";
  }

string PositionsPayload()
  {
   long off = ServerOffsetSeconds();
   string p = "{\"items\":[";
   int shown = 0;
   int total = PositionsTotal();
   for(int k = 0; k < total; k++)
     {
      ulong ticket = PositionGetTicket(k);  // selects the position for reading
      if(ticket == 0)
         continue;
      if(shown++ > 0)
         p += ",";
      string typ = PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY ? "buy" : "sell";
      p += "{\"ticket\":" + JStr(IntegerToString((long)ticket));
      p += ",\"symbol\":" + JStr(PositionGetString(POSITION_SYMBOL));
      p += ",\"type\":" + JStr(typ);
      p += ",\"volume\":" + JNum(PositionGetDouble(POSITION_VOLUME), 4);
      p += ",\"price_open\":" + JNum(PositionGetDouble(POSITION_PRICE_OPEN));
      double sl = PositionGetDouble(POSITION_SL), tp = PositionGetDouble(POSITION_TP);
      p += ",\"sl\":" + (sl > 0 ? JNum(sl) : "null");
      p += ",\"tp\":" + (tp > 0 ? JNum(tp) : "null");
      p += ",\"profit\":" + JNum(PositionGetDouble(POSITION_PROFIT), 2);
      p += ",\"time_ms\":" + IntegerToString(PositionGetInteger(POSITION_TIME_MSC) - off * 1000) + "}";
     }
   return p + "]}";
  }

string OrdersPayload()
  {
   long off = ServerOffsetSeconds();
   string p = "{\"items\":[";
   int shown = 0;
   int total = OrdersTotal();
   for(int k = 0; k < total; k++)
     {
      ulong ticket = OrderGetTicket(k);  // selects the pending order for reading
      if(ticket == 0)
         continue;
      if(shown++ > 0)
         p += ",";
      p += "{\"ticket\":" + JStr(IntegerToString((long)ticket));
      p += ",\"symbol\":" + JStr(OrderGetString(ORDER_SYMBOL));
      p += ",\"type\":" + JStr(IntegerToString(OrderGetInteger(ORDER_TYPE)));
      p += ",\"volume\":" + JNum(OrderGetDouble(ORDER_VOLUME_CURRENT), 4);
      p += ",\"price_open\":" + JNum(OrderGetDouble(ORDER_PRICE_OPEN));
      double sl = OrderGetDouble(ORDER_SL), tp = OrderGetDouble(ORDER_TP);
      p += ",\"sl\":" + (sl > 0 ? JNum(sl) : "null");
      p += ",\"tp\":" + (tp > 0 ? JNum(tp) : "null");
      p += ",\"time_ms\":" + IntegerToString(OrderGetInteger(ORDER_TIME_SETUP_MSC) - off * 1000) + "}";
     }
   return p + "]}";
  }

ENUM_TIMEFRAMES Tf(const string s)
  {
   if(s == "M1")
      return PERIOD_M1;
   if(s == "M5")
      return PERIOD_M5;
   if(s == "M15")
      return PERIOD_M15;
   if(s == "M30")
      return PERIOD_M30;
   if(s == "H1")
      return PERIOD_H1;
   if(s == "H4")
      return PERIOD_H4;
   if(s == "D1")
      return PERIOD_D1;
   return PERIOD_CURRENT;
  }

string BarsPayload(const string sym, const string tf, const int count)
  {
   MqlRates r[];
   ArraySetAsSeries(r, false);
   // start at 1: bar 0 is still forming and must not be sent as closed
   int n = CopyRates(sym, Tf(tf), 1, MathMin(count, 5000), r);
   long off = ServerOffsetSeconds();
   string p = "{\"symbol\":" + JStr(sym) + ",\"timeframe\":" + JStr(tf);
   p += ",\"time_basis\":\"utc\",\"server_utc_offset_s\":" + IntegerToString(off);
   p += ",\"closed_only\":true,\"items\":[";
   for(int k = 0; k < n; k++)
     {
      if(k > 0)
         p += ",";
      p += "{\"time\":" + IntegerToString((long)r[k].time - off);
      p += ",\"open\":" + JNum(r[k].open) + ",\"high\":" + JNum(r[k].high);
      p += ",\"low\":" + JNum(r[k].low) + ",\"close\":" + JNum(r[k].close);
      p += ",\"tick_volume\":" + IntegerToString(r[k].tick_volume);
      // real volume is 0 when the broker does not provide it: send null
      p += ",\"real_volume\":" + (r[k].real_volume > 0 ? IntegerToString(r[k].real_volume) : "null");
      p += ",\"spread\":" + IntegerToString(r[k].spread) + "}";
     }
   return p + "]}";
  }

string TicksPayload(const string sym, const int count)
  {
   MqlTick t[];
   int n = CopyTicks(sym, t, COPY_TICKS_INFO, 0, MathMin(count, 2000));
   long off = ServerOffsetSeconds();
   string p = "{\"symbol\":" + JStr(sym) + ",\"time_basis\":\"utc\",\"server_utc_offset_s\":";
   p += IntegerToString(off) + ",\"items\":[";
   for(int k = 0; k < MathMax(n, 0); k++)
     {
      if(k > 0)
         p += ",";
      p += "{\"time_ms\":" + IntegerToString(t[k].time_msc - off * 1000);
      p += ",\"bid\":" + (t[k].bid > 0 ? JNum(t[k].bid) : "null");
      p += ",\"ask\":" + (t[k].ask > 0 ? JNum(t[k].ask) : "null");
      p += ",\"volume\":" + (t[k].volume_real > 0 ? JNum(t[k].volume_real, 4) : "null") + "}";
     }
   return p + "]}";
  }

string DepthPayload(const string sym)
  {
   MqlBookInfo b[];
   string p = "{\"symbol\":" + JStr(sym) + ",\"levels\":[";
   if(MarketBookAdd(sym) && MarketBookGet(sym, b))
     {
      int n = MathMin(ArraySize(b), 200);
      for(int k = 0; k < n; k++)
        {
         if(k > 0)
            p += ",";
         bool ask = (b[k].type == BOOK_TYPE_SELL || b[k].type == BOOK_TYPE_SELL_MARKET);
         p += "{\"price\":" + JNum(b[k].price) + ",\"volume\":" + JNum(b[k].volume_real, 4);
         p += ",\"side\":" + JStr(ask ? "ask" : "bid") + "}";
        }
     }
   return p + "]}";
  }

//+------------------------------------------------------------------+
//| Minimal reading of the backend's reply (compact JSON)            |
//+------------------------------------------------------------------+
string JGetString(const string obj, const string key)
  {
   string pat = "\"" + key + "\":";
   int at = StringFind(obj, pat);
   if(at < 0)
      return "";
   int s = at + StringLen(pat);
   while(s < StringLen(obj) && StringGetCharacter(obj, s) == ' ')
      s++;
   if(StringGetCharacter(obj, s) != '"')
      return "";
   int e = StringFind(obj, "\"", s + 1);
   return e < 0 ? "" : StringSubstr(obj, s + 1, e - s - 1);
  }

long JGetInt(const string obj, const string key, const long dflt)
  {
   string pat = "\"" + key + "\":";
   int at = StringFind(obj, pat);
   if(at < 0)
      return dflt;
   int s = at + StringLen(pat);
   string num = "";
   for(int i = s; i < StringLen(obj); i++)
     {
      ushort c = StringGetCharacter(obj, i);
      if(c >= '0' && c <= '9')
         num += ShortToString(c);
      else
         if(c != ' ' || num != "")
            break;
     }
   return num == "" ? dflt : StringToInteger(num);
  }

void ServeRequests(const string reply)
  {
   int at = StringFind(reply, "\"requests\":[");
   if(at < 0)
      return;
   int pos = at;
   for(int guard = 0; guard < 20; guard++)
     {
      int s = StringFind(reply, "{", pos + 1);
      if(s < 0)
         break;
      int e = StringFind(reply, "}", s);
      if(e < 0)
         break;
      pos = e;
      string obj = StringSubstr(reply, s, e - s + 1);
      string typ = JGetString(obj, "type");
      string sym = JGetString(obj, "symbol");
      string rid = JGetString(obj, "request_id");
      if(sym == "" || rid == "")
         continue;
      string payload = "", kind = "", out;
      if(typ == "bars")
        {
         kind = "bars";
         payload = BarsPayload(sym, JGetString(obj, "timeframe"), (int)JGetInt(obj, "count", 1000));
        }
      else
         if(typ == "ticks")
           {
            kind = "ticks";
            payload = TicksPayload(sym, (int)JGetInt(obj, "count", 1000));
           }
         else
            if(typ == "depth")
              {
               kind = "depth";
               payload = DepthPayload(sym);
              }
            else
               if(typ == "symbol")
                 {
                  kind = "symbols";
                  payload = "{\"items\":[" + SymbolItem(sym) + "]}";
                 }
      // anything else is ignored: this EA has no other capability
      if(kind != "")
         Post(kind, payload, out, rid);
     }
  }

//+------------------------------------------------------------------+
//| Lifecycle                                                        |
//+------------------------------------------------------------------+
bool Hello()
  {
   MathSrand((uint)GetTickCount());
   g_session = StringFormat("s%I64x%04x", (long)TimeGMT(), MathRand());
   g_seq = 0;
   string reply;
   g_ok = Post("hello", HelloPayload(), reply);
   if(g_ok)
     {
      long server_ms = JGetInt(reply, "server_time_ms", 0);
      if(server_ms > 0)
         PrintFormat("ThanosBridge: connected; clock offset %I64d ms", server_ms - NowMs());
      g_last_symbols = 0;
     }
   return g_ok;
  }

int OnInit()
  {
   if(InpKeyId == "" || InpSecret == "" || StringLen(InpSecret) < 32)
     {
      Print("ThanosBridge: set InpKeyId and InpSecret from the issued v2 bridge key");
      return INIT_PARAMETERS_INCORRECT;
     }
   if(MQLInfoInteger(MQL_TESTER))
     {
      Print("ThanosBridge: WebRequest is not available in the Strategy Tester");
      return INIT_FAILED;
     }
   EventSetTimer(MathMax(InpTimerSeconds, 1));
   Hello();
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   EventKillTimer();
  }

void OnTimer()
  {
   string reply = "", out;
   if(TimeGMT() < g_wait_until)
      return;
   if(!g_ok && !Hello())
      return;
   if(!Post("heartbeat", "{}", reply))
     {
      // a refused session (restart, unpair) needs a new hello
      if(StringFind(reply, "unknown_session") >= 0 || StringFind(reply, "unknown_terminal") >= 0)
         g_ok = false;
      if(StringFind(reply, "not_paired") >= 0)
         g_wait_until = TimeGMT() + 60;
      return;
     }
   if(StringFind(reply, "\"paired\":true") < 0)
      return;  // nothing else is sent until an operator pairs this terminal
   Post("account", AccountPayload(), out);
   Post("positions", PositionsPayload(), out);
   Post("orders", OrdersPayload(), out);
   Post("quotes", QuotesPayload(), out);
   if(TimeGMT() - g_last_symbols >= InpSymbolsEvery)
     {
      if(Post("symbols", SymbolsPayload(), out))
         g_last_symbols = TimeGMT();
     }
   ServeRequests(reply);
  }

void OnTick() {}
//+------------------------------------------------------------------+
