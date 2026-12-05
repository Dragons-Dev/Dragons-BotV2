namespace DragonsDev.Bot.Core.Metadata;

public sealed record FeatureDefinition(string Key, string DisplayName, string Description);

public static class FeatureMetadata
{
    public static IReadOnlyList<FeatureDefinition> All { get; } =
    [
        new("economy", "Economy & Gambling", "Currency balances, transfers, betting pools, and minigames."),
        new("modmail", "Modmail Tickets", "Private user-to-staff support ticket channels."),
        new("moderation", "Moderation", "Warnings, bans, kicks, timeouts, and moderation event logs."),
        new("join2create", "Join-to-Create Voice", "Dynamic temporary voice channels with control panels."),
        new("tagesschau", "Tagesschau News", "Automated Tagesschau RSS news feed delivery."),
        new("reminders", "Event Reminders", "Scheduled server event reminders and sign-ups."),
        new("stats", "Server & Bot Stats", "User info and bot runtime statistics."),
        new("tools", "Utility Tools", "General utility commands such as password generation."),
    ];

    private static readonly Dictionary<string, FeatureDefinition> ByKey = All.ToDictionary(
        d => d.Key,
        StringComparer.OrdinalIgnoreCase);

    public static string GetDisplayName(string key)
    {
        if (string.IsNullOrWhiteSpace(key))
        {
            return string.Empty;
        }

        string normalized = key.Trim().ToLowerInvariant();
        return ByKey.TryGetValue(normalized, out FeatureDefinition? definition)
            ? definition.DisplayName
            : normalized;
    }
}
