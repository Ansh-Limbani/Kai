using Microsoft.Win32;
using System.IO;

namespace Kai.Desktop;

internal static class StartupManager
{
    private const string KeyPath = "Software\\Microsoft\\Windows\\CurrentVersion\\Run";
    private const string ValueName = "KAI";

    public static bool IsEnabled()
    {
        using var key = Registry.CurrentUser.OpenSubKey(KeyPath, false);
        return key?.GetValue(ValueName) is string;
    }

    public static void SetEnabled(bool enabled, string? executablePath = null)
    {
        using var key = Registry.CurrentUser.OpenSubKey(KeyPath, true) ?? Registry.CurrentUser.CreateSubKey(KeyPath);
        if (enabled)
        {
            var executable = executablePath;
            if (string.IsNullOrWhiteSpace(executable) || !executable.EndsWith("Kai.Desktop.exe", StringComparison.OrdinalIgnoreCase)) executable = Path.Combine(AppContext.BaseDirectory, "Kai.Desktop.exe");
            key.SetValue(ValueName, $"\"{executable}\" --background");
        }
        else key.DeleteValue(ValueName, false);
    }
}
