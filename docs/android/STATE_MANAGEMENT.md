# State management

Unidirectional. ViewModels expose `StateFlow`. Composables do not call the network.

The dashboard ViewModel still maps an unprobed `SystemSnapshot`. Pending screens are stateless composables with fixed honest copy.
