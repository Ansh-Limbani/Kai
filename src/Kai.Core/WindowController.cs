using System.Runtime.InteropServices;
using System.Text;

namespace Kai.Core;

public static class WindowController
{
    private const uint WmClose = 0x0010;
    private const int SwMinimize = 6;
    private const int SwMaximize = 3;
    private const int SwRestore = 9;

    public static ActionResult Execute(string target, string operation)
    {
        if (string.IsNullOrWhiteSpace(target)) return new(false, "A window name is required.");
        var window = FindWindow(target);
        if (window == IntPtr.Zero) return new(false, $"I couldn't find a visible window named {target}.");

        switch (operation.Trim().ToLowerInvariant())
        {
            case "minimize":
                ShowWindow(window, SwMinimize);
                return new(true, $"Minimize requested for {target}.");
            case "maximize":
                ShowWindow(window, SwMaximize);
                return new(true, $"Maximize requested for {target}.");
            case "restore":
            case "show":
                ShowWindow(window, SwRestore);
                return new(true, $"Restore requested for {target}.");
            case "close":
                PostMessage(window, WmClose, IntPtr.Zero, IntPtr.Zero);
                return new(true, $"Close requested for {target}. The app may ask you to save.");
            default:
                return new(false, $"I don't support the window operation {operation}.");
        }
    }

    private static IntPtr FindWindow(string requestedName)
    {
        var match = IntPtr.Zero;
        EnumWindows((handle, _) =>
        {
            if (!IsWindowVisible(handle)) return true;
            var length = GetWindowTextLength(handle);
            if (length == 0) return true;
            var title = new StringBuilder(length + 1);
            GetWindowText(handle, title, title.Capacity);
            if (title.ToString().Contains(requestedName, StringComparison.OrdinalIgnoreCase))
            {
                match = handle;
                return false;
            }
            return true;
        }, IntPtr.Zero);
        return match;
    }

    private delegate bool EnumWindowsCallback(IntPtr handle, IntPtr parameter);

    [DllImport("user32.dll")]
    private static extern bool EnumWindows(EnumWindowsCallback callback, IntPtr parameter);

    [DllImport("user32.dll")]
    private static extern bool IsWindowVisible(IntPtr handle);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetWindowText(IntPtr handle, StringBuilder text, int maxLength);

    [DllImport("user32.dll")]
    private static extern int GetWindowTextLength(IntPtr handle);

    [DllImport("user32.dll")]
    private static extern bool ShowWindow(IntPtr handle, int command);

    [DllImport("user32.dll")]
    private static extern bool PostMessage(IntPtr handle, uint message, IntPtr wParam, IntPtr lParam);
}
