using System.Diagnostics;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using System.Windows.Automation;
using Kai.Core;

namespace Kai.Desktop;

/// <summary>
/// Small, deliberately conservative bridge for applications that expose an accessible editor.
/// It never clicks Send or otherwise submits an external action automatically.
/// </summary>
public sealed class WindowsUiWorkflowAdapter : IExternalWorkflowAdapter
{
    public async Task<ActionResult> SendToAntigravityAsync(KaiAction action, CancellationToken cancellationToken = default)
    {
        var prompt = action.Payload?.Trim();
        if (string.IsNullOrWhiteSpace(prompt)) return new(false, "No prompt was provided for Antigravity.");

        if (!TryStartAntigravity())
        {
            return new(false, "I couldn't find Antigravity in the installed applications.");
        }

        var window = await FindAntigravityWindowAsync(cancellationToken);
        if (window is null)
        {
            return new(false, "Antigravity opened, but its window was not available for automation. No prompt was sent.");
        }

        try
        {
            var editor = FindEditable(window);
            if (editor is null || !editor.TryGetCurrentPattern(ValuePattern.Pattern, out var patternObject))
            {
                return new(false, "Antigravity opened, but no accessible editor was found. No prompt was sent.");
            }

            ((ValuePattern)patternObject).SetValue(prompt);
            var submit = FindAntigravitySubmitControl(window);
            if (submit is not null && TryInvoke(submit))
                return new(true, "Prompt submitted to Antigravity. Writing status was not independently verified.", "antigravity-prompt-submitted");
            return new(true, "Prompt placed in the Antigravity editor. It was not submitted.");
        }
        catch (ElementNotAvailableException)
        {
            return new(false, "Antigravity changed its editor before the prompt could be placed. No prompt was sent.");
        }
        catch (InvalidOperationException)
        {
            return new(false, "Antigravity did not allow its editor to be updated. No prompt was sent.");
        }
        catch (COMException)
        {
            return new(false, "Windows could not access the Antigravity editor. No prompt was sent.");
        }
    }

    public async Task<ActionResult> TypeInChatGptAsync(KaiAction action, CancellationToken cancellationToken = default)
    {
        var prompt = ExtractChatGptPrompt(action.Payload);
        if (string.IsNullOrWhiteSpace(prompt)) return new(false, "No ChatGPT text was provided. No text was entered.");

        if (!TryStartChatGpt()) return new(false, "Windows could not open ChatGPT. No text was entered.");

        var window = await FindChatGptWindowAsync(cancellationToken);
        if (window is null) return new(false, "ChatGPT opened, but its window was not available for automation. No text was entered.");

        try
        {
            var editor = FindEditable(window);
            if (editor is null || !editor.TryGetCurrentPattern(ValuePattern.Pattern, out var patternObject))
                return new(false, "ChatGPT did not expose an accessible message box. No text was entered.");

            ((ValuePattern)patternObject).SetValue(prompt);
            return new(true, "Text placed in the ChatGPT composer. It was not submitted.");
        }
        catch (ElementNotAvailableException)
        {
            return new(false, "ChatGPT changed its composer before the text could be placed. Nothing was submitted.");
        }
        catch (InvalidOperationException)
        {
            return new(false, "ChatGPT did not allow its composer to be updated. Nothing was submitted.");
        }
        catch (COMException)
        {
            return new(false, "Windows could not access the ChatGPT composer. Nothing was submitted.");
        }
    }

    public async Task<ActionResult> CallWhatsAppContactAsync(KaiAction action, CancellationToken cancellationToken = default)
    {
        var contact = ExtractWhatsAppContact(action.Payload);
        if (string.IsNullOrWhiteSpace(contact)) return new(false, "I could not identify a WhatsApp contact. No call was started.");
        if (!TryStartWhatsApp()) return new(false, "I couldn't find WhatsApp in the installed applications.");

        var window = await FindWhatsAppWindowAsync(cancellationToken);
        if (window is null) return new(false, "WhatsApp opened, but its window was not available for automation. No call was started.");

        try
        {
            var search = FindWhatsAppSearchBox(window);
            if (search is null || !search.TryGetCurrentPattern(ValuePattern.Pattern, out var searchPattern))
                return new(false, "WhatsApp did not expose an accessible contact search box. No call was started.");

            ((ValuePattern)searchPattern).SetValue(contact);
            var result = await FindWhatsAppContactAsync(window, contact, cancellationToken);
            if (result is null || !TryInvoke(result))
                return new(false, $"WhatsApp did not expose an exact selectable match for {contact}. No call was started.");

            await Task.Delay(500, cancellationToken);
            var callButton = FindWhatsAppCallButton(window);
            if (callButton is null || !TryInvoke(callButton))
                return new(false, $"WhatsApp selected {contact}, but no accessible voice-call control was found. No call was started.");

            return new(true, $"WhatsApp call request activated for {contact}. Connection status was not verified.", "whatsapp-call-requested");
        }
        catch (ElementNotAvailableException)
        {
            return new(false, "WhatsApp changed its contact view before the call could be started. No call was started.");
        }
        catch (InvalidOperationException)
        {
            return new(false, "WhatsApp did not allow its controls to be automated. No call was started.");
        }
        catch (COMException)
        {
            return new(false, "Windows could not access WhatsApp controls. No call was started.");
        }
    }

    private static string ExtractWhatsAppContact(string? payload)
    {
        if (string.IsNullOrWhiteSpace(payload)) return string.Empty;
        var match = Regex.Match(payload, @"(?:call|dial)\s+(?<contact>.+)$", RegexOptions.IgnoreCase | RegexOptions.Singleline);
        if (!match.Success) return string.Empty;
        var contact = match.Groups["contact"].Value.Trim();
        contact = Regex.Replace(contact, @"\s+(?:on|using|through)\s+whatsapp\s*$", string.Empty, RegexOptions.IgnoreCase).Trim();
        return contact.TrimEnd('.', '!', '?');
    }

    private static bool TryStartWhatsApp()
    {
        try
        {
            if (Process.Start(new ProcessStartInfo("whatsapp:") { UseShellExecute = true }) is not null) return true;
        }
        catch (Exception ex) when (ex is Win32Exception or InvalidOperationException or FileNotFoundException) { }

        try
        {
            return Process.Start(new ProcessStartInfo("explorer.exe", "shell:AppsFolder\\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App")
            {
                UseShellExecute = true,
                WindowStyle = ProcessWindowStyle.Hidden
            }) is not null;
        }
        catch (Exception ex) when (ex is Win32Exception or InvalidOperationException or FileNotFoundException)
        {
            return false;
        }
    }

    private static async Task<AutomationElement?> FindWhatsAppWindowAsync(CancellationToken cancellationToken)
    {
        var deadline = DateTime.UtcNow.AddSeconds(10);
        while (DateTime.UtcNow < deadline)
        {
            cancellationToken.ThrowIfCancellationRequested();
            try
            {
                var windows = AutomationElement.RootElement.FindAll(TreeScope.Children, Condition.TrueCondition);
                for (var index = 0; index < windows.Count; index++)
                {
                    var window = windows[index];
                    if (window.Current.Name.Contains("WhatsApp", StringComparison.OrdinalIgnoreCase)) return window;
                }
            }
            catch (Exception ex) when (ex is ElementNotAvailableException or COMException) { }

            await Task.Delay(250, cancellationToken);
        }

        return null;
    }

    private static AutomationElement? FindWhatsAppSearchBox(AutomationElement window)
    {
        var editableCondition = new OrCondition(
            new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Edit),
            new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Document));
        var edits = window.FindAll(TreeScope.Descendants, editableCondition);
        AutomationElement? fallback = null;
        for (var index = 0; index < edits.Count; index++)
        {
            var edit = edits[index];
            if (!edit.TryGetCurrentPattern(ValuePattern.Pattern, out _)) continue;
            fallback ??= edit;
            if (edit.Current.Name.Contains("search", StringComparison.OrdinalIgnoreCase)
                || edit.Current.Name.Contains("find", StringComparison.OrdinalIgnoreCase)) return edit;
        }

        return fallback;
    }

    private static async Task<AutomationElement?> FindWhatsAppContactAsync(AutomationElement window, string contact, CancellationToken cancellationToken)
    {
        var deadline = DateTime.UtcNow.AddSeconds(5);
        while (DateTime.UtcNow < deadline)
        {
            cancellationToken.ThrowIfCancellationRequested();
            try
            {
                var all = window.FindAll(TreeScope.Descendants, Condition.TrueCondition);
                for (var index = 0; index < all.Count; index++)
                {
                    var candidate = all[index];
                    var name = candidate.Current.Name.Trim();
                    if (string.Equals(name, contact, StringComparison.OrdinalIgnoreCase)
                        && (candidate.Current.ControlType == ControlType.ListItem
                            || candidate.Current.ControlType == ControlType.Button
                            || candidate.Current.ControlType == ControlType.TreeItem))
                        return candidate;
                }
            }
            catch (Exception ex) when (ex is ElementNotAvailableException or COMException) { }

            await Task.Delay(250, cancellationToken);
        }

        return null;
    }

    private static AutomationElement? FindWhatsAppCallButton(AutomationElement window)
    {
        var buttons = window.FindAll(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Button));
        for (var index = 0; index < buttons.Count; index++)
        {
            var name = buttons[index].Current.Name.Trim();
            if (name.Contains("voice call", StringComparison.OrdinalIgnoreCase)
                || name.Contains("audio call", StringComparison.OrdinalIgnoreCase)
                || string.Equals(name, "call", StringComparison.OrdinalIgnoreCase)) return buttons[index];
        }

        return null;
    }

    private static bool TryInvoke(AutomationElement element)
    {
        if (!element.TryGetCurrentPattern(InvokePattern.Pattern, out var patternObject)) return false;
        ((InvokePattern)patternObject).Invoke();
        return true;
    }

    private static string ExtractChatGptPrompt(string? payload)
    {
        if (string.IsNullOrWhiteSpace(payload)) return string.Empty;
        var text = payload.Trim();
        var match = Regex.Match(text, @"(?:type|write|enter|put|paste)\s+(?<prompt>.+)$", RegexOptions.IgnoreCase | RegexOptions.Singleline);
        if (match.Success) return match.Groups["prompt"].Value.Trim().TrimStart(':');
        var promptMarker = text.IndexOf("prompt:", StringComparison.OrdinalIgnoreCase);
        if (promptMarker >= 0) return text[(promptMarker + "prompt:".Length)..].Trim();
        return string.Empty;
    }

    private static bool TryStartChatGpt()
    {
        try
        {
            return Process.Start(new ProcessStartInfo("https://chatgpt.com/") { UseShellExecute = true }) is not null;
        }
        catch (Exception ex) when (ex is Win32Exception or InvalidOperationException or FileNotFoundException)
        {
            return false;
        }
    }

    private static async Task<AutomationElement?> FindChatGptWindowAsync(CancellationToken cancellationToken)
    {
        var deadline = DateTime.UtcNow.AddSeconds(10);
        while (DateTime.UtcNow < deadline)
        {
            cancellationToken.ThrowIfCancellationRequested();
            try
            {
                var windows = AutomationElement.RootElement.FindAll(TreeScope.Children, Condition.TrueCondition);
                for (var index = 0; index < windows.Count; index++)
                {
                    var window = windows[index];
                    var name = window.Current.Name;
                    if (name.Contains("ChatGPT", StringComparison.OrdinalIgnoreCase) || name.Contains("OpenAI", StringComparison.OrdinalIgnoreCase)) return window;
                }
            }
            catch (Exception ex) when (ex is ElementNotAvailableException or COMException)
            {
                // Retry while the browser is loading the page.
            }

            await Task.Delay(250, cancellationToken);
        }

        return null;
    }

    private static AutomationElement? FindEditable(AutomationElement window)
    {
        var edits = window.FindAll(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Edit));
        AutomationElement? fallback = null;
        for (var index = 0; index < edits.Count; index++)
        {
            var edit = edits[index];
            if (!edit.TryGetCurrentPattern(ValuePattern.Pattern, out _)) continue;
            fallback ??= edit;
            var name = edit.Current.Name;
            if (name.Contains("message", StringComparison.OrdinalIgnoreCase)
                || name.Contains("prompt", StringComparison.OrdinalIgnoreCase)
                || name.Contains("chat", StringComparison.OrdinalIgnoreCase)) return edit;
        }

        return fallback;
    }

    private static AutomationElement? FindAntigravitySubmitControl(AutomationElement window)
    {
        var buttons = window.FindAll(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Button));
        for (var index = 0; index < buttons.Count; index++)
        {
            var name = buttons[index].Current.Name.Trim();
            if (name.Equals("send", StringComparison.OrdinalIgnoreCase)
                || name.Contains("send prompt", StringComparison.OrdinalIgnoreCase)
                || name.Equals("submit", StringComparison.OrdinalIgnoreCase)
                || name.Equals("run", StringComparison.OrdinalIgnoreCase)) return buttons[index];
        }

        return null;
    }

    private static bool TryStartAntigravity()
    {
        try
        {
            return Process.Start(new ProcessStartInfo(
                "explorer.exe",
                "shell:AppsFolder\\Google.AntigravityIDE")
            {
                UseShellExecute = true,
                WindowStyle = ProcessWindowStyle.Hidden
            }) is not null;
        }
        catch (Exception ex) when (ex is Win32Exception or InvalidOperationException or FileNotFoundException)
        {
            return false;
        }
    }

    private static async Task<AutomationElement?> FindAntigravityWindowAsync(CancellationToken cancellationToken)
    {
        var deadline = DateTime.UtcNow.AddSeconds(8);
        while (DateTime.UtcNow < deadline)
        {
            cancellationToken.ThrowIfCancellationRequested();
            try
            {
                var windows = AutomationElement.RootElement.FindAll(TreeScope.Children, Condition.TrueCondition);
                for (var index = 0; index < windows.Count; index++)
                {
                    var window = windows[index];
                    if (window.Current.Name.Contains("Antigravity", StringComparison.OrdinalIgnoreCase)) return window;
                }
            }
            catch (Exception ex) when (ex is ElementNotAvailableException or COMException)
            {
                // The desktop can change while an Electron window is starting. Retry below.
            }

            await Task.Delay(250, cancellationToken);
        }

        return null;
    }
}
