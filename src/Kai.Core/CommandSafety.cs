namespace Kai.Core;

public static class CommandSafety
{
    private static readonly string[] BlockedFragments = [
        "format ", "diskpart", "shutdown", "restart-computer", "stop-computer", "remove-item", "del /s", "del /f", "rmdir /s", "reg delete", "takeown", "icacls", "cipher /w"
    ];

    public static bool IsBlocked(string command)
    {
        var normalized = command.Trim().ToLowerInvariant();
        return normalized.Length == 0 || BlockedFragments.Any(normalized.Contains);
    }
}
