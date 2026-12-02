using Kai.Core;
using System.Runtime.Versioning;

namespace Kai.Core.Tests;

[SupportedOSPlatform("windows")]
public sealed class CommandPlannerTests
{
    private readonly CommandPlanner _planner = new();

    [Fact]
    public async Task Copy_commands_require_confirmation()
    {
        var action = await _planner.PlanAsync("copy D:\\project\\notes.txt to C:\\backup\\notes.txt");
        Assert.Equal(ActionKind.CopyFile, action.Kind);
        Assert.Equal(RiskLevel.Confirm, action.Risk);
        Assert.Equal("D:\\project\\notes.txt", action.Source);
    }

    [Fact]
    public async Task Unknown_commands_are_blocked()
    {
        var action = await _planner.PlanAsync("delete every file on my computer");
        Assert.Equal(RiskLevel.Blocked, action.Risk);
        Assert.Equal(ActionKind.None, action.Kind);
    }

    [Fact]
    public async Task Urls_are_safe_to_open()
    {
        var action = await _planner.PlanAsync("open https://chatgpt.com");
        Assert.Equal(ActionKind.OpenUrl, action.Kind);
        Assert.Equal(RiskLevel.Safe, action.Risk);
    }

    [Fact]
    public void Provider_json_cannot_enable_unsupported_actions()
    {
        var action = PlanJsonParser.Parse("{\"action\":\"delete_files\",\"target\":\"C:\\\\*\"}", "delete everything");
        Assert.Equal(ActionKind.None, action.Kind);
        Assert.Equal(RiskLevel.Blocked, action.Risk);
    }

    [Fact]
    public void Provider_copy_plan_is_always_confirmation_gated()
    {
        var action = PlanJsonParser.Parse("{\"action\":\"copy_file\",\"source\":\"D:\\\\a.txt\",\"target\":\"C:\\\\a.txt\"}", "copy a file");
        Assert.Equal(ActionKind.CopyFile, action.Kind);
        Assert.Equal(RiskLevel.Confirm, action.Risk);
    }

    [Fact]
    public void Voice_gate_requires_wake_word_before_commands()
    {
        var gate = new VoiceCommandGate();
        Assert.Equal(VoiceEventKind.Ignored, gate.Accept("open whatsapp").Kind);
        Assert.Equal(VoiceEventKind.WakeWord, gate.Accept("hey kai").Kind);
        var command = gate.Accept("open whatsapp");
        Assert.Equal(VoiceEventKind.Command, command.Kind);
        Assert.False(gate.IsAwake);
    }

    [Fact]
    public void Permission_gate_can_disable_file_actions()
    {
        var action = new KaiAction(ActionKind.CopyFile, "copy", RiskLevel.Confirm, "D:\\a", "C:\\a");
        var reason = PermissionGate.DenialReason(action, new PermissionProfile(AllowFileOperations: false));
        Assert.Contains("File operations", reason);
    }

    [Fact]
    public void Voice_gate_accepts_common_wake_recognition_variants()
    {
        var gate = new VoiceCommandGate();
        Assert.Equal(VoiceEventKind.WakeWord, gate.Accept("Hey Kay!").Kind);
    }

    [Fact]
    public void Voice_gate_accepts_stop_phrases()
    {
        var gate = new VoiceCommandGate();
        gate.Accept("hey kai");
        Assert.Equal(VoiceEventKind.Sleep, gate.Accept("stop kai").Kind);
    }

    [Fact]
    public void Start_menu_resolver_does_not_accept_blank_names()
    {
        Assert.Null(WindowsAppResolver.FindStartMenuShortcut("   "));
    }

    [Fact]
    public async Task Whatsapp_call_is_confirmation_gated_and_explicit()
    {
        var action = await _planner.PlanAsync("open WhatsApp and call Dharma Chat");
        Assert.Equal(ActionKind.WhatsAppCall, action.Kind);
        Assert.Equal(RiskLevel.Confirm, action.Risk);
    }

    [Fact]
    public async Task Wake_word_and_command_can_be_spoken_in_one_phrase()
    {
        var gate = new VoiceCommandGate();
        var voiceEvent = gate.Accept("Hey Kai, open Notepad");
        Assert.Equal(VoiceEventKind.Command, voiceEvent.Kind);
        Assert.Equal("open Notepad", voiceEvent.Text);
        var action = await _planner.PlanAsync(voiceEvent.Text);
        Assert.Equal(ActionKind.LaunchApplication, action.Kind);
    }

    [Fact]
    public async Task Launch_synonym_is_supported()
    {
        var action = await _planner.PlanAsync("launch Notepad");
        Assert.Equal(ActionKind.LaunchApplication, action.Kind);
    }

    [Fact]
    public async Task Antigravity_open_command_launches_without_prompt_injection()
    {
        var action = await _planner.PlanAsync("open Antigravity");
        Assert.Equal(ActionKind.LaunchApplication, action.Kind);
        Assert.Equal("Antigravity", action.Target);
    }

    [Fact]
    public async Task Chatgpt_new_chat_command_opens_chatgpt()
    {
        var action = await _planner.PlanAsync("open ChatGPT in a new chat");
        Assert.Equal(ActionKind.OpenChatGpt, action.Kind);
    }

    [Fact]
    public async Task Spoken_punctuation_is_removed_from_app_target()
    {
        var action = await _planner.PlanAsync("open Notepad.");
        Assert.Equal("Notepad", action.Target);
    }

    [Fact]
    public async Task Polite_voice_lead_ins_are_accepted()
    {
        var action = await _planner.PlanAsync("Could you please open up the Calculator app?");
        Assert.Equal(ActionKind.LaunchApplication, action.Kind);
        Assert.Equal("the Calculator app", action.Target);
    }

    [Fact]
    public async Task Help_commands_are_safe_and_local()
    {
        var action = await _planner.PlanAsync("what can you do");
        Assert.Equal(ActionKind.Help, action.Kind);
        Assert.Equal(RiskLevel.Safe, action.Risk);
        var result = await new SafeActionExecutor().ExecuteAsync(action);
        Assert.True(result.Succeeded);
        Assert.Contains("open apps", result.Message, StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public async Task Show_assistant_commands_are_safe_and_local()
    {
        var action = await _planner.PlanAsync("show yourself");
        Assert.Equal(ActionKind.ShowAssistant, action.Kind);
        Assert.Equal(RiskLevel.Safe, action.Risk);
    }

    [Fact]
    public async Task Status_commands_are_safe_and_local()
    {
        var action = await _planner.PlanAsync("are you listening");
        Assert.Equal(ActionKind.Status, action.Kind);
        Assert.Equal(RiskLevel.Safe, action.Risk);
    }

    [Fact]
    public async Task Window_minimize_is_supported_without_confirmation()
    {
        var action = await _planner.PlanAsync("minimize Chrome");
        Assert.Equal(ActionKind.ControlWindow, action.Kind);
        Assert.Equal(RiskLevel.Safe, action.Risk);
        Assert.Equal("Chrome", action.Target);
    }

    [Fact]
    public async Task Window_close_requires_confirmation()
    {
        var action = await _planner.PlanAsync("close WhatsApp");
        Assert.Equal(ActionKind.ControlWindow, action.Kind);
        Assert.Equal(RiskLevel.Confirm, action.Risk);
    }

    [Fact]
    public async Task Chatgpt_typing_requires_confirmation_and_external_permission()
    {
        var action = await _planner.PlanAsync("open ChatGPT in a new chat and type a prompt about NVIDIA");
        Assert.Equal(ActionKind.TypeInChatGpt, action.Kind);
        Assert.Equal(RiskLevel.Confirm, action.Risk);
        var reason = PermissionGate.DenialReason(action, new PermissionProfile(AllowExternalActions: false));
        Assert.Contains("External integrations", reason);
    }

    [Fact]
    public async Task Antigravity_requests_are_composed_by_the_configured_provider()
    {
        var path = Path.Combine(Path.GetTempPath(), $"kai-test-{Guid.NewGuid():N}.bin");
        try
        {
            var settings = new SettingsStore(path);
            await settings.SaveAsync(new ProviderSettings("Groq", "test-model", "test-key"));
            var planner = new ValidatedAiPlanner(settings, (prompt, _, _) => Task.FromResult("Build the requested Needora feature with tests."));
            var action = await planner.PlanAsync("make a Needora prompt and send it to Antigravity");
            Assert.Equal(ActionKind.SendToAntigravity, action.Kind);
            Assert.Equal("Build the requested Needora feature with tests.", action.Payload);
        }
        finally
        {
            File.Delete(path);
        }
    }

    [Fact]
    public void Provider_chatgpt_typing_plan_is_confirmation_gated()
    {
        var action = PlanJsonParser.Parse("{\"action\":\"type_in_chatgpt\",\"payload\":\"type hello\"}", "type hello");
        Assert.Equal(ActionKind.TypeInChatGpt, action.Kind);
        Assert.Equal(RiskLevel.Confirm, action.Risk);
    }

    [Fact]
    public void Provider_json_inside_markdown_is_still_validated()
    {
        var action = PlanJsonParser.Parse("Here is the plan:\n```json\n{\"action\":\"launch_application\",\"target\":\"Notepad\"}\n```", "open Notepad");
        Assert.Equal(ActionKind.LaunchApplication, action.Kind);
        Assert.Equal("Notepad", action.Target);
    }

    [Fact]
    public void Known_packaged_apps_have_fallback_ids()
    {
        Assert.NotNull(WindowsAppResolver.FindKnownAppUserModelId("WhatsApp"));
        Assert.NotNull(WindowsAppResolver.FindKnownAppUserModelId("Calculator"));
        Assert.NotNull(WindowsAppResolver.FindKnownAppUserModelId("the Calculator app"));
    }

    [Fact]
    public void Installed_start_apps_can_be_resolved_without_hardcoding_every_app()
    {
        Assert.NotNull(WindowsAppResolver.FindInstalledAppUserModelId("Calculator"));
    }

    [Fact]
    public async Task Packaged_app_launch_falls_back_to_shell_apps_folder_without_starting_a_real_app()
    {
        var calls = new List<(string FileName, string? Arguments)>();
        var executor = new SafeActionExecutor(processStarter: (fileName, arguments) =>
        {
            calls.Add((fileName, arguments));
            return fileName.Equals("explorer.exe", StringComparison.OrdinalIgnoreCase);
        });
        var result = await executor.ExecuteAsync(new KaiAction(ActionKind.LaunchApplication, "open Calculator", RiskLevel.Safe, Target: "Calculator"));
        Assert.True(result.Succeeded);
        Assert.Contains(calls, call => call.FileName.Equals("explorer.exe", StringComparison.OrdinalIgnoreCase)
            && call.Arguments?.Contains("Microsoft.WindowsCalculator", StringComparison.OrdinalIgnoreCase) == true);
    }

    [Fact]
    public async Task System_commands_require_permission_and_confirmation()
    {
        var action = await _planner.PlanAsync("run command whoami");
        Assert.Equal(ActionKind.RunShellCommand, action.Kind);
        Assert.Equal(RiskLevel.Confirm, action.Risk);
        Assert.True(CommandSafety.IsBlocked("shutdown /s /t 0"));
    }

    [Fact]
    public async Task Permission_enabled_safe_command_executes_and_captures_output()
    {
        var executor = new SafeActionExecutor();
        executor.UpdatePermissions(new PermissionProfile(AllowShellCommands: true));
        var result = await executor.ExecuteAsync(new KaiAction(ActionKind.RunShellCommand, "echo", RiskLevel.Confirm, Payload: "echo KAI"));
        Assert.True(result.Succeeded);
        Assert.Contains("KAI", result.Detail ?? "");
    }

    [Fact]
    public async Task Confirmed_file_copy_is_written_and_verified()
    {
        var folder = Path.Combine(Path.GetTempPath(), $"kai-copy-{Guid.NewGuid():N}");
        var source = Path.Combine(folder, "source.txt");
        var destination = Path.Combine(folder, "destination.txt");
        try
        {
            Directory.CreateDirectory(folder);
            await File.WriteAllTextAsync(source, "KAI copy smoke test");
            var executor = new SafeActionExecutor();
            executor.UpdatePermissions(new PermissionProfile(AllowFileOperations: true));
            var action = new KaiAction(ActionKind.CopyFile, "copy", RiskLevel.Confirm, source, destination);
            var result = ActionVerifier.Verify(action, await executor.ExecuteAsync(action));
            Assert.True(result.Succeeded);
            Assert.Equal("KAI copy smoke test", await File.ReadAllTextAsync(destination));
            Assert.Contains("verified", result.Message, StringComparison.OrdinalIgnoreCase);
        }
        finally
        {
            if (Directory.Exists(folder)) Directory.Delete(folder, recursive: true);
        }
    }

    [Fact]
    public async Task Elevated_command_requires_confirmation_and_permission()
    {
        var action = await _planner.PlanAsync("run as administrator whoami");
        Assert.Equal(ActionKind.RunElevatedCommand, action.Kind);
        Assert.Equal(RiskLevel.Confirm, action.Risk);
        var reason = PermissionGate.DenialReason(action, new PermissionProfile(AllowElevatedOperations: false));
        Assert.Contains("Elevated operations", reason);
    }

    [Fact]
    public void Task_sequence_splits_only_explicit_step_boundaries()
    {
        var steps = TaskSequence.Split("open Notepad then run command whoami");
        Assert.Equal(2, steps.Count);
        Assert.Equal("open Notepad", steps[0]);
        Assert.Equal("run command whoami", steps[1]);
    }

    [Fact]
    public void Task_sequence_accepts_spoken_and_then_boundary()
    {
        var steps = TaskSequence.Split("open Notepad and then run command whoami");
        Assert.Equal(2, steps.Count);
        Assert.Equal("open Notepad", steps[0]);
        Assert.Equal("run command whoami", steps[1]);
    }

    [Fact]
    public async Task Task_history_round_trips_through_persistent_store()
    {
        var path = Path.Combine(Path.GetTempPath(), $"kai-tasks-{Guid.NewGuid():N}.json");
        try
        {
            var store = new TaskStore(path);
            await store.AppendAsync(new TaskRecord(DateTimeOffset.UtcNow, "open Notepad", "Launched", true));
            var records = await store.LoadAsync();
            Assert.Single(records);
            Assert.Equal("open Notepad", records[0].Command);
            Assert.True(records[0].Succeeded);
        }
        finally
        {
            File.Delete(path);
        }
    }

    [Fact]
    public void Successful_external_workflow_is_not_reported_as_verified()
    {
        var action = new KaiAction(ActionKind.WhatsAppCall, "call", RiskLevel.Confirm);
        var result = ActionVerifier.Verify(action, new ActionResult(true, "opened"));
        Assert.False(result.Succeeded);
        Assert.Contains("not verified", result.Message);
    }

    [Fact]
    public void Verified_antigravity_editor_placement_is_preserved()
    {
        var action = new KaiAction(ActionKind.SendToAntigravity, "prompt", RiskLevel.Confirm);
        var result = ActionVerifier.Verify(action, new ActionResult(true, "Prompt placed in the Antigravity editor."));
        Assert.True(result.Succeeded);
    }

    [Fact]
    public void WhatsApp_call_request_is_not_reported_as_connected()
    {
        var action = new KaiAction(ActionKind.WhatsAppCall, "call", RiskLevel.Confirm);
        var result = ActionVerifier.Verify(action, new ActionResult(true, "WhatsApp call request activated. Connection status was not verified.", "whatsapp-call-requested"));
        Assert.True(result.Succeeded);
        Assert.Contains("not verified", result.Message, StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public async Task External_adapter_actions_are_routed_only_with_permission()
    {
        var adapter = new RecordingExternalAdapter();
        var executor = new SafeActionExecutor(adapter);
        executor.UpdatePermissions(new PermissionProfile(AllowExternalActions: true));

        var antigravity = await executor.ExecuteAsync(new KaiAction(ActionKind.SendToAntigravity, "prompt", RiskLevel.Confirm, Payload: "build it"));
        var chatgpt = await executor.ExecuteAsync(new KaiAction(ActionKind.TypeInChatGpt, "type", RiskLevel.Confirm, Payload: "type it"));
        var whatsapp = await executor.ExecuteAsync(new KaiAction(ActionKind.WhatsAppCall, "call", RiskLevel.Confirm, Payload: "call Dharma"));

        Assert.True(antigravity.Succeeded);
        Assert.True(chatgpt.Succeeded);
        Assert.Equal("whatsapp-call-requested", whatsapp.Detail);
        Assert.Equal(3, adapter.Calls);

        executor.UpdatePermissions(new PermissionProfile(AllowExternalActions: false));
        var denied = await executor.ExecuteAsync(new KaiAction(ActionKind.TypeInChatGpt, "type", RiskLevel.Confirm, Payload: "type it"));
        Assert.False(denied.Succeeded);
        Assert.Equal(3, adapter.Calls);
    }

    private sealed class RecordingExternalAdapter : IExternalWorkflowAdapter
    {
        public int Calls { get; private set; }
        public Task<ActionResult> SendToAntigravityAsync(KaiAction action, CancellationToken cancellationToken = default)
        {
            Calls++;
            return Task.FromResult(new ActionResult(true, "prompt placed"));
        }
        public Task<ActionResult> TypeInChatGptAsync(KaiAction action, CancellationToken cancellationToken = default)
        {
            Calls++;
            return Task.FromResult(new ActionResult(true, "text placed"));
        }
        public Task<ActionResult> CallWhatsAppContactAsync(KaiAction action, CancellationToken cancellationToken = default)
        {
            Calls++;
            return Task.FromResult(new ActionResult(true, "call request activated", "whatsapp-call-requested"));
        }
    }
}
