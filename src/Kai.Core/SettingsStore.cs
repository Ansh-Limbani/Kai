using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Runtime.Versioning;

namespace Kai.Core;

[SupportedOSPlatform("windows")]
public sealed class SettingsStore
{
    private readonly string _path;
    public SettingsStore(string? path = null) => _path = path ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "KAI", "settings.bin");

    public async Task<ProviderSettings> LoadAsync()
    {
        if (!File.Exists(_path)) return new("Groq", "llama-3.3-70b-versatile", "");
        try
        {
            var protectedBytes = await File.ReadAllBytesAsync(_path);
            var json = ProtectedData.Unprotect(protectedBytes, null, DataProtectionScope.CurrentUser);
            return JsonSerializer.Deserialize<ProviderSettings>(json) ?? new("Groq", "llama-3.3-70b-versatile", "");
        }
        catch { return new("Groq", "llama-3.3-70b-versatile", ""); }
    }

    public async Task<KaiSettings> LoadKaiSettingsAsync()
    {
        if (!File.Exists(_path)) return new(new("Groq", "llama-3.3-70b-versatile", ""), new());
        try
        {
            var protectedBytes = await File.ReadAllBytesAsync(_path);
            var json = ProtectedData.Unprotect(protectedBytes, null, DataProtectionScope.CurrentUser);
            var settings = JsonSerializer.Deserialize<KaiSettings>(json);
            if (settings?.Provider is not null) return settings;
        }
        catch { }
        return new(await LoadAsync(), new());
    }

    public async Task SaveKaiSettingsAsync(KaiSettings settings)
    {
        var folder = Path.GetDirectoryName(_path)!;
        Directory.CreateDirectory(folder);
        var json = JsonSerializer.SerializeToUtf8Bytes(settings);
        var protectedBytes = ProtectedData.Protect(json, null, DataProtectionScope.CurrentUser);
        await AtomicWriteAsync(protectedBytes);
    }

    public async Task SaveAsync(ProviderSettings settings)
    {
        var folder = Path.GetDirectoryName(_path)!;
        Directory.CreateDirectory(folder);
        var json = JsonSerializer.SerializeToUtf8Bytes(settings);
        var protectedBytes = ProtectedData.Protect(json, null, DataProtectionScope.CurrentUser);
        await AtomicWriteAsync(protectedBytes);
    }

    private async Task AtomicWriteAsync(byte[] protectedBytes)
    {
        var temporaryPath = $"{_path}.{Guid.NewGuid():N}.tmp";
        try
        {
            await File.WriteAllBytesAsync(temporaryPath, protectedBytes);
            File.Move(temporaryPath, _path, overwrite: true);
        }
        finally
        {
            if (File.Exists(temporaryPath)) File.Delete(temporaryPath);
        }
    }
}
