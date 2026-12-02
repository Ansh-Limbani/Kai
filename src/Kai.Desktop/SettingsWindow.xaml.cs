using System.Windows;
using System.IO;
using Kai.Core;

namespace Kai.Desktop;

public partial class SettingsWindow : Window
{
    private readonly SettingsStore _store = new();
    private KaiSettings _settings = new(new("Groq", "llama-3.3-70b-versatile", ""), new());
    public SettingsWindow() { InitializeComponent(); Loaded += async (_, _) => await LoadAsync(); }

    private async Task LoadAsync()
    {
        _settings = await _store.LoadKaiSettingsAsync();
        var settings = _settings.Provider;
        ProviderBox.SelectedIndex = settings.Provider.ToLowerInvariant() switch
        {
            "nvidia" => 1,
            "openrouter" => 2,
            _ => 0
        };
        ModelBox.Text = settings.Model;
        KeyBox.Password = settings.ApiKey;
        StartupBox.IsChecked = StartupManager.IsEnabled();
        AppsBox.IsChecked = _settings.Permissions.AllowApplicationLaunch;
        FilesBox.IsChecked = _settings.Permissions.AllowFileOperations;
        BrowserBox.IsChecked = _settings.Permissions.AllowBrowserOpen;
        ShellBox.IsChecked = _settings.Permissions.AllowShellCommands;
        ExternalBox.IsChecked = _settings.Permissions.AllowExternalActions;
        ElevatedBox.IsChecked = _settings.Permissions.AllowElevatedOperations;
    }

    private async void SaveClick(object sender, RoutedEventArgs e)
    {
        var provider = (ProviderBox.SelectedItem as System.Windows.Controls.ComboBoxItem)?.Content?.ToString() ?? "Groq";
        await _store.SaveKaiSettingsAsync(new KaiSettings(
            new ProviderSettings(provider, ModelBox.Text.Trim(), KeyBox.Password),
            new PermissionProfile(
                AllowApplicationLaunch: AppsBox.IsChecked == true,
                AllowFileOperations: FilesBox.IsChecked == true,
                AllowBrowserOpen: BrowserBox.IsChecked == true,
                AllowExternalActions: ExternalBox.IsChecked == true,
                AllowShellCommands: ShellBox.IsChecked == true,
                AllowElevatedOperations: ElevatedBox.IsChecked == true)));
        StartupManager.SetEnabled(StartupBox.IsChecked == true, Path.Combine(AppContext.BaseDirectory, "Kai.Desktop.exe"));
        DialogResult = true;
        Close();
    }
    private void CancelClick(object sender, RoutedEventArgs e) { DialogResult = false; Close(); }
}
