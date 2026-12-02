using System.Windows;
using System.Windows.Interop;

namespace Kai.Desktop;

internal static class Program
{
    [STAThread]
    public static void Main(string[] args)
    {
        using var singleInstance = new Mutex(true, "KAI.WindowsDesktopAssistant.AnshLimbani", out var isFirstInstance);
        if (!isFirstInstance) return;

        var app = new System.Windows.Application { ShutdownMode = ShutdownMode.OnMainWindowClose };
        app.DispatcherUnhandledException += (_, e) =>
        {
            RuntimeLog.Write($"dispatcher-error type={e.Exception.GetType().Name}");
            e.Handled = true;
        };
        var window = new MainWindow();
        app.MainWindow = window;
        var background = args.Any(arg => arg.Equals("--background", StringComparison.OrdinalIgnoreCase));
        if (background) window.Opacity = 0;
        window.SourceInitialized += (_, _) => RuntimeLog.Write($"source-initialized handle={new WindowInteropHelper(window).Handle}");
        window.Loaded += (_, _) => RuntimeLog.Write("window-loaded");
        window.Show();
        if (background) { window.Hide(); window.Opacity = 1; }
        app.Run();
    }
}
