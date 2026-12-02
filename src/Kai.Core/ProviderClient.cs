using System.Net.Http.Json;
using System.Text.Json;

namespace Kai.Core;

public sealed class ProviderClient(HttpClient httpClient)
{
    public async Task<string> CompleteAsync(string prompt, ProviderSettings settings, CancellationToken cancellationToken = default)
    {
        if (string.IsNullOrWhiteSpace(settings.ApiKey)) return "No API key is configured. I can still handle verified local commands.";
        var (endpoint, model) = settings.Provider.ToLowerInvariant() switch
        {
            "nvidia" => ("https://integrate.api.nvidia.com/v1/chat/completions", settings.Model),
            "openrouter" => ("https://openrouter.ai/api/v1/chat/completions", settings.Model),
            _ => ("https://api.groq.com/openai/v1/chat/completions", settings.Model)
        };
        using var request = new HttpRequestMessage(HttpMethod.Post, endpoint);
        request.Headers.Authorization = new("Bearer", settings.ApiKey);
        request.Content = JsonContent.Create(new { model, messages = new[] { new { role = "user", content = prompt } }, temperature = 0.2 });
        using var response = await httpClient.SendAsync(request, cancellationToken);
        var body = await response.Content.ReadAsStringAsync(cancellationToken);
        response.EnsureSuccessStatusCode();
        using var json = JsonDocument.Parse(body);
        return json.RootElement.GetProperty("choices")[0].GetProperty("message").GetProperty("content").GetString() ?? "";
    }
}
