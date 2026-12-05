using DragonsDev.Bot.Core.Enums;

namespace DragonsDev.Bot.Core.Metadata;

public enum SettingValueKind
{
    Role,
    TextChannel,
    VoiceChannel,
    Category,
    AnyChannel,
    Text,
}

public sealed record SettingDefinition(
    SettingKey Key,
    string DisplayName,
    SettingValueKind ValueKind,
    string Description);

public static class SettingMetadata
{
    public static IReadOnlyList<SettingDefinition> All { get; } =
    [
        new(SettingKey.TeamRole, "Team Role", SettingValueKind.Role, "Role granted staff/team bot permissions."),
        new(SettingKey.VerifiedRole, "Verified Role", SettingValueKind.Role, "Role assigned to verified members."),
        new(SettingKey.ModLogChannel, "Mod Log Channel", SettingValueKind.TextChannel, "Channel for moderation action logs."),
        new(SettingKey.AuditLogChannel, "Audit-Log Channel", SettingValueKind.TextChannel, "Channel for server audit event logs."),
        new(SettingKey.ModmailChannel, "Modmail Channel", SettingValueKind.AnyChannel, "Channel or category for modmail tickets."),
        new(SettingKey.VerificationChannel, "Verification Channel", SettingValueKind.TextChannel, "Channel for member verification."),
        new(SettingKey.Join2CreateChannel, "Join2Create Channel", SettingValueKind.VoiceChannel, "Voice channel that spawns temporary voice rooms."),
        new(SettingKey.TagesschauChannel, "Tagesschau Channel", SettingValueKind.TextChannel, "Channel for automated Tagesschau news posts."),
        new(SettingKey.FeedbackChannel, "Feedback Channel", SettingValueKind.TextChannel, "Channel where user feedback is forwarded."),
        new(SettingKey.CurrencyName, "Currency Name", SettingValueKind.Text, "Display name of the server economy currency."),
    ];

    private static readonly Dictionary<SettingKey, SettingDefinition> ByKey = All.ToDictionary(d => d.Key);

    public static SettingDefinition Get(SettingKey key)
        => ByKey.TryGetValue(key, out SettingDefinition? definition)
            ? definition
            : new SettingDefinition(key, key.ToString(), SettingValueKind.Text, string.Empty);

    public static string GetDisplayName(SettingKey key) => Get(key).DisplayName;

    public static string FormatDiscordValue(SettingKey key, string rawValue)
    {
        SettingValueKind kind = Get(key).ValueKind;
        return kind switch
        {
            SettingValueKind.Role when ulong.TryParse(rawValue, out _) => $"<@&{rawValue}>",
            SettingValueKind.TextChannel or SettingValueKind.VoiceChannel or SettingValueKind.Category or SettingValueKind.AnyChannel
                when ulong.TryParse(rawValue, out _) => $"<#{rawValue}>",
            _ => $"`{rawValue}`",
        };
    }

    public static bool TryParse(string? input, out SettingKey key)
    {
        if (string.IsNullOrWhiteSpace(input))
        {
            key = default;
            return false;
        }

        string trimmed = input.Trim();
        if (Enum.TryParse(trimmed, ignoreCase: true, out key) && Enum.IsDefined(key))
        {
            return true;
        }

        SettingDefinition? byDisplayName = All.FirstOrDefault(
            d => d.DisplayName.Equals(trimmed, StringComparison.OrdinalIgnoreCase));

        if (byDisplayName is not null)
        {
            key = byDisplayName.Key;
            return true;
        }

        key = default;
        return false;
    }
}
