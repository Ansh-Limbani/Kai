using Kai.Core;

var store = new SettingsStore();
var current = await store.LoadKaiSettingsAsync();
var permissions = new PermissionProfile(
    AllowApplicationLaunch: true,
    AllowFileOperations: true,
    AllowBrowserOpen: true,
    AllowExternalActions: true,
    AllowShellCommands: true,
    AllowElevatedOperations: true);
await store.SaveKaiSettingsAsync(current with { Permissions = permissions });
Console.WriteLine("KAI capability profile updated.");
