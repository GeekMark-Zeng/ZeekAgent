export const providerFailures: Record<string, string> = {
  model_not_configured: "Choose a coordination model, then retry.",
  model_authentication_failed: "The provider rejected the API key. Update authentication in provider settings.",
  model_permission_denied: "The provider denied access. Check the account and model permissions.",
  model_not_found: "The provider could not find the model or API route. Check the model, protocol, and base URL.",
  model_rate_limited: "The provider reported a rate or quota limit. Check account limits before retrying.",
  model_timeout: "The provider request timed out. Check connectivity and retry.",
  model_connection_failed: "Could not connect to the provider. Check the base URL, network, and TLS configuration.",
  model_service_unavailable: "The provider reported a server error. Try again later.",
};
