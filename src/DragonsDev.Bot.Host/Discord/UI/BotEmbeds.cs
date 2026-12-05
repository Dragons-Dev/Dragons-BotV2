using DisCatSharp.Entities;

namespace DragonsDev.Bot.Host.Discord.UI;

public static class BotEmbeds
{
    public static readonly DiscordColor PrimaryColor = new(0xE67E22);
    public static readonly DiscordColor SuccessColor = new(0x2ECC71);
    public static readonly DiscordColor WarningColor = new(0xF1C40F);
    public static readonly DiscordColor ErrorColor = new(0xE74C3C);
    public static readonly DiscordColor InfoColor = new(0x3498DB);

    private const string DefaultFooter = "Dragons-Bot";

    public static DiscordEmbedBuilder Primary(string title, string? description = null, string? footer = null)
        => Create(PrimaryColor, title, description, footer);

    public static DiscordEmbedBuilder Success(string title, string? description = null, string? footer = null)
        => Create(SuccessColor, $"✅ {title}", description, footer);

    public static DiscordEmbedBuilder Warning(string title, string? description = null, string? footer = null)
        => Create(WarningColor, $"⚠️ {title}", description, footer);

    public static DiscordEmbedBuilder Error(string title, string? description = null, string? footer = null)
        => Create(ErrorColor, $"❌ {title}", description, footer);

    public static DiscordEmbedBuilder Info(string title, string? description = null, string? footer = null)
        => Create(InfoColor, $"ℹ️ {title}", description, footer);

    private static DiscordEmbedBuilder Create(
        DiscordColor color,
        string title,
        string? description,
        string? footer)
    {
        DiscordEmbedBuilder builder = new DiscordEmbedBuilder()
            .WithTitle(title)
            .WithColor(color)
            .WithFooter(string.IsNullOrWhiteSpace(footer) ? DefaultFooter : $"{DefaultFooter} • {footer}")
            .WithTimestamp(DateTimeOffset.UtcNow);

        if (!string.IsNullOrWhiteSpace(description))
        {
            builder.WithDescription(description);
        }

        return builder;
    }
}
