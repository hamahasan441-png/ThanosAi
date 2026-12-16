package ai.thanos.app

import ai.thanos.core.network.AiChatApi
import ai.thanos.core.network.ChatMessageDto
import ai.thanos.core.network.ChatRequestDto
import ai.thanos.core.network.RetrofitAiChatApiFactory
import ai.thanos.core.network.apiFailure
import ai.thanos.feature.command.CommandAccessActions
import ai.thanos.feature.command.CommandAccessState
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import javax.inject.Inject
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/**
 * CP-057: free text in the command bar goes to the real backend gateway
 * (POST /ai/chat). The input stays in the field on every failure, the request
 * can be cancelled, and an answer is shown only after the backend returns it.
 */
@HiltViewModel
class CommandAccessViewModel @Inject constructor() : ViewModel() {
    private val api: AiChatApi = RetrofitAiChatApiFactory().create(BuildConfig.API_BASE_URL)
    private val _state = MutableStateFlow(CommandAccessState())
    val state: StateFlow<CommandAccessState> = _state.asStateFlow()
    private var job: Job? = null

    fun onQuery(q: String) {
        _state.value = _state.value.copy(query = q, error = "", answer = null, provider = "", model = "")
    }

    fun ask() {
        val text = _state.value.query.trim()
        if (text.isEmpty() || _state.value.busy) return
        job?.cancel()
        _state.value = _state.value.copy(busy = true, error = "", answer = null, provider = "", model = "")
        job = viewModelScope.launch {
            try {
                val reply = api.chat(ChatRequestDto(messages = listOf(ChatMessageDto(role = "user", content = text))))
                _state.value = _state.value.copy(
                    busy = false,
                    answer = reply.content,
                    provider = reply.provider,
                    model = reply.model,
                    recent = (listOf(text) + _state.value.recent).distinct().take(5),
                )
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                val f = apiFailure(e)
                _state.value = _state.value.copy(
                    busy = false,
                    error = if (f.offline) {
                        "The backend did not answer. Your text is kept."
                    } else {
                        "${f.message.ifBlank { "The request failed" }} (${f.code})"
                    },
                )
            }
        }
    }

    fun cancel() {
        job?.cancel()
        job = null
        _state.value = _state.value.copy(busy = false, error = "Cancelled. Your text is kept.")
    }

    val actions = CommandAccessActions(onQuery = ::onQuery, onSubmit = ::ask, onCancel = ::cancel)
}
