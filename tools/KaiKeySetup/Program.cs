using Kai.Core;

var raw = Environment.GetEnvironmentVariable("KAI_SETUP_SECRET");
if (string.IsNullOrWhiteSpace(raw)) throw new InvalidOperationException("No setup secret was supplied.");
var key = raw.Replace("&#x20;", " ", StringComparison.Ordinal).Trim();
if (!key.StartsWith("gsk_", StringComparison.Ordinal)) throw new InvalidOperationException("The supplied value is not a Groq key.");

var store = new SettingsStore();
var existing = await store.LoadKaiSettingsAsync();
var provider = existing.Provider with { Provider = "Groq", ApiKey = key };
await store.SaveKaiSettingsAsync(existing with { Provider = provider });
Console.WriteLine("Groq provider configured securely for the current Windows user.");
