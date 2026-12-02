namespace Kai.Core;

public static class ActionVerifier
{
    public static ActionResult Verify(KaiAction action, ActionResult result)
    {
        if (!result.Succeeded) return result;
        return action.Kind switch
        {
            ActionKind.CopyFile when !string.IsNullOrWhiteSpace(result.Detail) && File.Exists(result.Detail) => result with { Message = "File copied and verified successfully." },
            ActionKind.CopyFile => new(false, "The copy command returned success, but the destination could not be verified.", result.Detail),
            ActionKind.RunShellCommand or ActionKind.RunElevatedCommand => result,
            ActionKind.SendToAntigravity => result,
            ActionKind.TypeInChatGpt => result,
            ActionKind.WhatsAppCall when result.Detail == "whatsapp-call-requested" => result,
            ActionKind.WhatsAppCall => result with { Succeeded = false, Message = "The external app was prepared, but the requested external action was not verified." },
            _ => result
        };
    }
}
