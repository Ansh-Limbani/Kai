using System.Text.RegularExpressions;

namespace Kai.Core;

public sealed class TaskSequence
{
    private static readonly Regex Boundary = new(@"\s+(?:and\s+then|then|after\s+that)\s+", RegexOptions.IgnoreCase | RegexOptions.Compiled);

    public static IReadOnlyList<string> Split(string command)
    {
        if (string.IsNullOrWhiteSpace(command)) return [];
        var parts = Boundary.Split(command).Where(part => !string.IsNullOrWhiteSpace(part)).Select(part => part.Trim()).ToArray();
        return parts.Length == 0 ? [command.Trim()] : parts;
    }
}
