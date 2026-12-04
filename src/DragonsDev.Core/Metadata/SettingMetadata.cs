using DragonsDev.Core.Enums;

namespace DragonsDev.Core.Metadata;

public sealed record SettingDefinition(SettingKey Key, string DisplayName, string Description);

public static class SettingMetadata
{
    public static IReadOnlyList<SettingDefinition> All { get; } =
    [
        new(SettingKey.LogChannelId, "Log Channel", "Channel ID for moderation and audit logs."),
        new(SettingKey.ModmailCategoryId, "Modmail Category", "Category ID where modmail ticket channels are created."),
        new(SettingKey.TagesschauChannelId, "Tagesschau News Channel", "Channel ID for automated Tagesschau news posts."),
        new(SettingKey.JoinToCreateChannelId, "Join-to-Create Voice Channel", "Voice channel ID that spawns temporary voice channels."),
        new(SettingKey.WelcomeChannelId, "Welcome Channel", "Channel ID for welcome announcements."),
        new(SettingKey.CurrencyName, "Currency Name", "Display name of the server economy currency."),
    ];

    private static readonly Dictionary<SettingKey, SettingDefinition> ByKey = All.ToDictionary(d => d.Key);

    public static SettingDefinition Get(SettingKey key)
        => ByKey.TryGetValue(key, out SettingDefinition? definition)
            ? definition
            : new SettingDefinition(key, key.ToString(), string.Empty);

    public static string GetDisplayName(SettingKey key) => Get(key).DisplayName;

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
