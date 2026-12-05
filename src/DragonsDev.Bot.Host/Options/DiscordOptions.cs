namespace DragonsDev.Bot.Host.Options;

public sealed class DiscordOptions
{
    public const string SectionName = "Discord";

    public string Token { get; set; } = string.Empty;

    /// <summary>
    /// Optional guild ID for instant slash command registration during development.
    /// Leave null/0 to register commands globally.
    /// </summary>
    public ulong? DebugGuildId { get; set; }

    public string EmojiAssetsPath { get; set; } = "assets";
}
