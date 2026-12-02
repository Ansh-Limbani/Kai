using System.Diagnostics;
using System.Text.Json;

namespace Kai.Core;

public static class WindowsAppResolver
{
    private static readonly object AppCacheLock = new();
    private static IReadOnlyList<(string Name, string AppId)>? _installedApps;
    private static DateTime _installedAppsLoadedAt;

    public static string? FindKnownAppUserModelId(string requestedName)
    {
        return Normalize(requestedName) switch
        {
            "whatsapp" => "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App",
            "calculator" => "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App",
            "notepad" => "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
            _ => null
        };
    }

    public static string? FindStartMenuShortcut(string requestedName)
    {
        var name = Normalize(requestedName);
        if (name.Length == 0) return null;
        var roots = new[]
        {
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.StartMenu), "Programs"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonStartMenu), "Programs")
        };
        foreach (var root in roots.Where(Directory.Exists))
        {
            try
            {
                foreach (var shortcut in Directory.EnumerateFiles(root, "*.*", SearchOption.AllDirectories))
                {
                    var extension = Path.GetExtension(shortcut);
                    if (!extension.Equals(".lnk", StringComparison.OrdinalIgnoreCase) && !extension.Equals(".url", StringComparison.OrdinalIgnoreCase)) continue;
                    var title = Normalize(Path.GetFileNameWithoutExtension(shortcut));
                    if (title.Equals(name, StringComparison.OrdinalIgnoreCase) || title.Contains(name, StringComparison.OrdinalIgnoreCase) || name.Contains(title, StringComparison.OrdinalIgnoreCase)) return shortcut;
                }
            }
            catch (UnauthorizedAccessException) { }
            catch (IOException) { }
        }
        return null;
    }

    public static string? FindInstalledAppUserModelId(string requestedName)
    {
        var name = Normalize(requestedName);
        if (name.Length == 0) return null;
        var apps = GetInstalledApps();
        var exact = apps.FirstOrDefault(app => Normalize(app.Name).Equals(name, StringComparison.OrdinalIgnoreCase));
        if (!string.IsNullOrWhiteSpace(exact.AppId)) return exact.AppId;
        var partial = apps.FirstOrDefault(app => Normalize(app.Name).Contains(name, StringComparison.OrdinalIgnoreCase) || name.Contains(Normalize(app.Name), StringComparison.OrdinalIgnoreCase));
        return string.IsNullOrWhiteSpace(partial.AppId) ? null : partial.AppId;
    }

    private static IReadOnlyList<(string Name, string AppId)> GetInstalledApps()
    {
        lock (AppCacheLock)
        {
            if (_installedApps is not null && DateTime.UtcNow - _installedAppsLoadedAt < TimeSpan.FromSeconds(30)) return _installedApps;
            _installedApps = LoadInstalledApps();
            _installedAppsLoadedAt = DateTime.UtcNow;
            return _installedApps;
        }
    }

    private static IReadOnlyList<(string Name, string AppId)> LoadInstalledApps()
    {
        try
        {
            using var process = new Process
            {
                StartInfo = new ProcessStartInfo("powershell.exe")
                {
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true
                }
            };
            process.StartInfo.ArgumentList.Add("-NoProfile");
            process.StartInfo.ArgumentList.Add("-NonInteractive");
            process.StartInfo.ArgumentList.Add("-Command");
            process.StartInfo.ArgumentList.Add("Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress");
            if (!process.Start()) return [];
            var output = process.StandardOutput.ReadToEnd();
            if (!process.WaitForExit(3000) || process.ExitCode != 0 || string.IsNullOrWhiteSpace(output)) return [];
            using var document = JsonDocument.Parse(output);
            var apps = new List<(string Name, string AppId)>();
            if (document.RootElement.ValueKind == JsonValueKind.Array)
            {
                foreach (var item in document.RootElement.EnumerateArray()) AddApp(item, apps);
            }
            else AddApp(document.RootElement, apps);
            return apps;
        }
        catch (Exception ex) when (ex is JsonException or InvalidOperationException or IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception)
        {
            return [];
        }
    }

    private static void AddApp(JsonElement item, ICollection<(string Name, string AppId)> apps)
    {
        var name = item.TryGetProperty("Name", out var nameProperty) ? nameProperty.GetString() : null;
        var appId = item.TryGetProperty("AppID", out var appIdProperty) ? appIdProperty.GetString() : null;
        if (!string.IsNullOrWhiteSpace(name) && !string.IsNullOrWhiteSpace(appId)) apps.Add((name, appId));
    }

    private static string Normalize(string value)
    {
        var normalized = value.Trim().Trim('"').TrimEnd(':').Replace("  ", " ", StringComparison.Ordinal).ToLowerInvariant();
        if (normalized.StartsWith("the ", StringComparison.Ordinal)) normalized = normalized[4..];
        if (normalized.EndsWith(" app", StringComparison.Ordinal)) normalized = normalized[..^4].TrimEnd();
        return normalized;
    }
}
