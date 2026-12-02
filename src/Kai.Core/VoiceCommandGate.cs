namespace Kai.Core;

public enum VoiceEventKind { Ignored, WakeWord, Command, Sleep }
public sealed record VoiceEvent(VoiceEventKind Kind, string Text = "");

public sealed class VoiceCommandGate(string wakePhrase = "hey kai")
{
    public bool IsAwake { get; private set; }

    public VoiceEvent Accept(string phrase)
    {
        var text = phrase.Trim().Trim('.', ',', '!', '?').Replace(',', ' ').Replace(':', ' ').Replace("  ", " ", StringComparison.Ordinal);
        if (text.Length == 0) return new(VoiceEventKind.Ignored);
        var wake = text.Equals(wakePhrase, StringComparison.OrdinalIgnoreCase) || text.Equals("hey k i", StringComparison.OrdinalIgnoreCase) || text.Equals("hey kay", StringComparison.OrdinalIgnoreCase);
        if (wake) { IsAwake = true; return new(VoiceEventKind.WakeWord, text); }
        var wakePrefix = text.StartsWith(wakePhrase + " ", StringComparison.OrdinalIgnoreCase) || text.StartsWith("hey k i ", StringComparison.OrdinalIgnoreCase) || text.StartsWith("hey kay ", StringComparison.OrdinalIgnoreCase);
        if (wakePrefix)
        {
            var prefixLength = text.StartsWith(wakePhrase, StringComparison.OrdinalIgnoreCase) ? wakePhrase.Length : text.StartsWith("hey k i", StringComparison.OrdinalIgnoreCase) ? "hey k i".Length : "hey kay".Length;
            var command = text[prefixLength..].Trim().TrimStart(',', ':').Trim();
            IsAwake = false;
            return command.Length == 0 ? new(VoiceEventKind.WakeWord, text) : new(VoiceEventKind.Command, command);
        }
        if (text.Equals("cancel", StringComparison.OrdinalIgnoreCase)
            || text.Equals("stop listening", StringComparison.OrdinalIgnoreCase)
            || text.Equals("stop kai", StringComparison.OrdinalIgnoreCase)
            || text.Equals("go to sleep", StringComparison.OrdinalIgnoreCase)) { IsAwake = false; return new(VoiceEventKind.Sleep, text); }
        if (!IsAwake) return new(VoiceEventKind.Ignored, text);
        IsAwake = false;
        return new(VoiceEventKind.Command, text);
    }
}
