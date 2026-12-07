using System.Speech.Recognition;
using System.Speech.Synthesis;
using System.Windows;
using System.Windows.Input;
using System.Collections.ObjectModel;
using System.Net.Http;
using System.ComponentModel;
using System.Drawing;
using Microsoft.Win32;
using Kai.Core;

namespace Kai.Desktop;

public partial class MainWindow : Window
{
    private readonly IPlanner _planner;
    private readonly SafeActionExecutor _executor;
    private readonly SpeechSynthesizer _voice = new();
    private readonly TaskStore _taskStore = new();
    private readonly ObservableCollection<TaskRecord> _activity = [];
    private readonly VoiceCommandGate _voiceGate = new();
    private readonly SemaphoreSlim _commandGate = new(1, 1);
    private CancellationTokenSource? _commandCancellation;
    private SpeechRecognitionEngine? _recognizer;
    private bool _expanded;
    private bool _stoppingRecognizer;
    private bool _closed;
    private bool _allowClose;
    private readonly System.Windows.Forms.NotifyIcon _trayIcon;

    public MainWindow()
    {
        InitializeComponent();
        _executor = new SafeActionExecutor(new WindowsUiWorkflowAdapter());
        ActivityList.ItemsSource = _activity;
        var settings = new SettingsStore();
        _planner = new ValidatedAiPlanner(
            new ProviderClient(new HttpClient { Timeout = TimeSpan.FromSeconds(25) }),
            settings);
        _trayIcon = new System.Windows.Forms.NotifyIcon
        {
            Icon = SystemIcons.Application,
            Visible = true,
            Text = "KAI · say Hey Kai"
        };
        _trayIcon.DoubleClick += (_, _) => ShowPet();
        var menu = new System.Windows.Forms.ContextMenuStrip();
        menu.Items.Add("Show KAI", null, (_, _) => ShowPet());
        menu.Items.Add("Exit KAI", null, (_, _) => ExitFromTray());
        _trayIcon.ContextMenuStrip = menu;
        SystemEvents.PowerModeChanged += PowerModeChanged;
    }

    private void OnLoaded(object sender, RoutedEventArgs e)
    {
        Left = SystemParameters.WorkArea.Right - Width - 20;
        Top = SystemParameters.WorkArea.Bottom - Height - 20;
        _ = LoadActivityAsync();
        _ = LoadPermissionsAsync();
        // Keep Hey Kai microphone listening opt-in; user enables it explicitly via Listen button.
        ListenButton.Content = "Listen";
        StatusText.Text = "Ready";
        _trayIcon.Text = "KAI · ready";
        Pet.SetListening(false);
    }

    private async Task LoadPermissionsAsync()
    {
        var settings = await new SettingsStore().LoadKaiSettingsAsync();
        _executor.UpdatePermissions(settings.Permissions);
    }

    private async Task LoadActivityAsync()
    {
        foreach (var item in await _taskStore.LoadAsync()) _activity.Add(item);
        if (_activity.Count > 0) ActivityList.ScrollIntoView(_activity[^1]);
    }

    private void ListenClick(object sender, RoutedEventArgs e)
    {
        if (_recognizer is null) StartListening(); else StopListening();
    }

    private void StartListening()
    {
        try
        {
            _stoppingRecognizer = false;
            _recognizer = new SpeechRecognitionEngine();
            var wakeChoices = new Choices("hey kai", "hey kay", "hey k i");
            _recognizer.LoadGrammar(new Grammar(new GrammarBuilder(wakeChoices)) { Name = "KAI wake word" });
            _recognizer.LoadGrammar(new DictationGrammar());
            _recognizer.SpeechRecognized += SpeechRecognized;
            _recognizer.RecognizeCompleted += RecognitionCompleted;
            _recognizer.SetInputToDefaultAudioDevice();
            _recognizer.RecognizeAsync(RecognizeMode.Multiple);
            ListenButton.Content = "Stop listening";
            StatusText.Text = "Listening";
            _trayIcon.Text = "KAI · listening for Hey Kai";
            RuntimeLog.Write("voice-listening");
            StatusDot.Fill = new System.Windows.Media.SolidColorBrush(System.Windows.Media.Color.FromRgb(139, 124, 255));
        }
        catch (Exception ex) { _recognizer?.Dispose(); _recognizer = null; StatusText.Text = "Microphone unavailable: " + ex.Message; _trayIcon.Text = "KAI · microphone unavailable"; RuntimeLog.Write($"voice-error type={ex.GetType().Name}"); Pet.SetListening(false); }
    }

    private void SpeechRecognized(object? sender, SpeechRecognizedEventArgs e)
    {
        if (e.Result.Confidence < 0.45) return;
        var phrase = e.Result.Text;
        _ = Dispatcher.InvokeAsync(() => HandleSpeechAsync(phrase));
    }

    private async Task HandleSpeechAsync(string phrase)
    {
        var voiceEvent = _voiceGate.Accept(phrase);
        if (voiceEvent.Kind == VoiceEventKind.WakeWord) { StatusText.Text = "Listening"; Pet.SetAwake(true); _voice.SpeakAsync("Yes?"); return; }
        if (voiceEvent.Kind == VoiceEventKind.Sleep) { _commandCancellation?.Cancel(); StatusText.Text = "Ready"; Pet.SetAwake(false); return; }
        if (voiceEvent.Kind == VoiceEventKind.Command) { await RunCommandAsync(voiceEvent.Text); }
    }

    private void RecognitionCompleted(object? sender, RecognizeCompletedEventArgs e)
    {
        if (_stoppingRecognizer || _closed) return;
        Dispatcher.InvokeAsync(() =>
        {
            if (_recognizer is null) return;
            StatusText.Text = e.Error is null ? "Listening" : "Voice paused — retrying";
            _trayIcon.Text = e.Error is null ? "KAI · listening for Hey Kai" : "KAI · voice paused, retrying";
            RuntimeLog.Write(e.Error is null ? "voice-recognition-cycle-complete" : $"voice-recognition-error type={e.Error.GetType().Name}");
            try { _recognizer.RecognizeAsync(RecognizeMode.Multiple); } catch { StatusText.Text = "Microphone unavailable"; _trayIcon.Text = "KAI · microphone unavailable"; }
        });
    }

    private void PowerModeChanged(object? sender, PowerModeChangedEventArgs e)
    {
        if (e.Mode != PowerModes.Resume || _closed) return;
        Dispatcher.InvokeAsync(() =>
        {
            if (_closed) return;
            StopListening();
            StartListening();
            Pet.SetListening(true);
        });
    }

    private async Task RunCommandAsync(string command)
    {
        if (string.IsNullOrWhiteSpace(command)) return;
        await _commandGate.WaitAsync();
        var messages = new List<string>();
        using var commandCancellation = new CancellationTokenSource();
        _commandCancellation = commandCancellation;
        try
        {
            StatusText.Text = "Working";
            Pet.SetAwake(true);
            TranscriptText.Text = command;
            var steps = TaskSequence.Split(command);
            foreach (var step in steps)
            {
                var action = await _planner.PlanAsync(step, commandCancellation.Token);
                RuntimeLog.Write($"action-planned kind={action.Kind} risk={action.Risk}");
                if (action.Risk == RiskLevel.Confirm)
                {
                    var answer = System.Windows.MessageBox.Show(action.Description + "\n\nAllow this action?", "KAI confirmation", MessageBoxButton.YesNo, MessageBoxImage.Warning);
                    if (answer != MessageBoxResult.Yes) { await RecordAsync(step, "Cancelled by you.", false); ResultText.Text = "Cancelled."; return; }
                }
                ActionResult rawResult;
                if (action.Kind == ActionKind.ShowAssistant)
                {
                    ShowPet();
                    rawResult = new(true, "KAI is ready. Showing the assistant panel.");
                }
                else if (action.Kind == ActionKind.Status)
                {
                    rawResult = new(true, _recognizer is null ? "KAI is running, but the microphone listener is stopped." : "KAI is running in the background and listening for Hey Kai.");
                }
                else
                {
                    rawResult = await _executor.ExecuteAsync(action, commandCancellation.Token);
                }
                var result = ActionVerifier.Verify(action, rawResult);
                RuntimeLog.Write($"action-result kind={action.Kind} succeeded={result.Succeeded}");
                messages.Add(result.Message);
                ResultText.Text = result.Message;
                await RecordAsync(step, result.Message, result.Succeeded);
                if (!result.Succeeded) break;
            }
        }
        catch (OperationCanceledException)
        {
            messages.Add("The request was cancelled.");
            ResultText.Text = "The request was cancelled.";
        }
        catch (Exception)
        {
            const string message = "I couldn't complete that request. No unverified action was reported as successful.";
            RuntimeLog.Write("command-error");
            messages.Add(message);
            ResultText.Text = message;
            await RecordAsync(command, message, false);
        }
        finally
        {
            if (!_stoppingRecognizer) StatusText.Text = "Listening";
            Pet.SetAwake(false);
            if (ReferenceEquals(_commandCancellation, commandCancellation)) _commandCancellation = null;
            _commandGate.Release();
        }
        if (messages.Count > 0) _voice.SpeakAsync(string.Join(" ", messages));
    }

    private async Task RecordAsync(string command, string outcome, bool succeeded)
    {
        var item = new TaskRecord(DateTimeOffset.Now, command, outcome, succeeded);
        _activity.Add(item);
        while (_activity.Count > 50) _activity.RemoveAt(0);
        ActivityList.ScrollIntoView(item);
        await _taskStore.AppendAsync(item);
    }

    private void RunClick(object sender, RoutedEventArgs e) { var command = CommandBox.Text; CommandBox.Clear(); _ = RunCommandAsync(command); }
    private void CommandKeyDown(object sender, System.Windows.Input.KeyEventArgs e) { if (e.Key == Key.Enter) { RunClick(sender, e); e.Handled = true; } }
    private void QuickChatClick(object sender, RoutedEventArgs e) => _ = RunCommandAsync("open https://chatgpt.com");
    private void QuickWhatsAppClick(object sender, RoutedEventArgs e) => _ = RunCommandAsync("open whatsapp");
    private void ExpandClick(object sender, RoutedEventArgs e)
    {
        _expanded = !_expanded;
        DetailsPanel.Visibility = _expanded ? Visibility.Visible : Visibility.Collapsed;
        Height = _expanded ? 610 : 188;
        Top = SystemParameters.WorkArea.Bottom - Height - 20;
    }

    private void StopListening()
    {
        _commandCancellation?.Cancel(); _stoppingRecognizer = true; _recognizer?.RecognizeAsyncStop(); _recognizer?.Dispose(); _recognizer = null; ListenButton.Content = "Start listening"; StatusText.Text = "Ready"; _trayIcon.Text = "KAI · listening stopped"; StatusDot.Fill = new System.Windows.Media.SolidColorBrush(System.Windows.Media.Color.FromRgb(107, 224, 175)); Pet.SetListening(false); Pet.SetAwake(false);
    }
    private void SettingsClick(object sender, RoutedEventArgs e)
    {
        var settings = new SettingsWindow { Owner = this };
        settings.ShowDialog();
        _ = LoadPermissionsAsync();
    }
    private void CloseClick(object sender, RoutedEventArgs e) => Hide();
    private void ShowPet() { Dispatcher.Invoke(() => { Show(); WindowState = WindowState.Normal; Activate(); }); }
    private void ExitFromTray() { _allowClose = true; _trayIcon.Visible = false; Close(); }
    protected override void OnClosing(CancelEventArgs e) { if (!_allowClose) { e.Cancel = true; Hide(); } base.OnClosing(e); }
    protected override void OnClosed(EventArgs e) { _closed = true; SystemEvents.PowerModeChanged -= PowerModeChanged; StopListening(); _voice.Dispose(); _trayIcon.Dispose(); base.OnClosed(e); }
}
