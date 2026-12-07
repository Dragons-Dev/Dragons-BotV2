using DisCatSharp.Entities;
using DisCatSharp.Enums;
using DragonsDev.Bot.Host.Discord.UI;

namespace DragonsDev.Bot.Host.Discord.Join2Create;

public static class Join2CreateCustomIds
{
    public const string Prefix = "j2c:";

    public const string RenameButton = "j2c:btn:rename";
    public const string LimitButton = "j2c:btn:limit";
    public const string BitrateButton = "j2c:btn:bitrate";
    public const string ClaimButton = "j2c:btn:claim";
    public const string BanUserButton = "j2c:btn:ban_user";
    public const string UnbanUserButton = "j2c:btn:unban_user";
    public const string BanRoleButton = "j2c:btn:ban_role";
    public const string UnbanRoleButton = "j2c:btn:unban_role";
    public const string ResetButton = "j2c:btn:reset";

    public const string RenameModal = "j2c:modal:rename";
    public const string RenameInput = "j2c:input:name";

    public const string LimitModal = "j2c:modal:limit";
    public const string LimitInput = "j2c:input:limit";

    public const string BitrateModal = "j2c:modal:bitrate";
    public const string BitrateInput = "j2c:input:bitrate";

    public const string BanUserSelect = "j2c:select:ban_user";
    public const string UnbanUserSelect = "j2c:select:unban_user";
    public const string BanRoleSelect = "j2c:select:ban_role";
    public const string UnbanRoleSelect = "j2c:select:unban_role";
}

public static class VoiceBoardBuilder
{
    public static DiscordMessageBuilder BuildMessage(DiscordMember owner)
    {
        DiscordEmbedBuilder embed = BotEmbeds.Primary(
            "🎙️ Voice Board",
            $"Welcome {owner.Mention}! Use the controls below to manage your temporary voice channel.",
            footer: "Join2Create");

        if (!string.IsNullOrWhiteSpace(owner.AvatarUrl))
        {
            embed.WithThumbnail(owner.AvatarUrl);
        }

        DiscordActionRowComponent row1 = new(
        [
            new DiscordButtonComponent(ButtonStyle.Primary, Join2CreateCustomIds.RenameButton, "Rename", emoji: new DiscordComponentEmoji("✏️")),
            new DiscordButtonComponent(ButtonStyle.Primary, Join2CreateCustomIds.LimitButton, "User Limit", emoji: new DiscordComponentEmoji("👥")),
            new DiscordButtonComponent(ButtonStyle.Primary, Join2CreateCustomIds.BitrateButton, "Bitrate", emoji: new DiscordComponentEmoji("🎛️")),
            new DiscordButtonComponent(ButtonStyle.Success, Join2CreateCustomIds.ClaimButton, "Claim", emoji: new DiscordComponentEmoji("👑")),
        ]);

        DiscordActionRowComponent row2 = new(
        [
            new DiscordButtonComponent(ButtonStyle.Danger, Join2CreateCustomIds.BanUserButton, "Ban User", emoji: new DiscordComponentEmoji("🚫")),
            new DiscordButtonComponent(ButtonStyle.Secondary, Join2CreateCustomIds.UnbanUserButton, "Unban User", emoji: new DiscordComponentEmoji("🔓")),
        ]);

        DiscordActionRowComponent row3 = new(
        [
            new DiscordButtonComponent(ButtonStyle.Danger, Join2CreateCustomIds.BanRoleButton, "Ban Role", emoji: new DiscordComponentEmoji("🛡️")),
            new DiscordButtonComponent(ButtonStyle.Secondary, Join2CreateCustomIds.UnbanRoleButton, "Unban Role", emoji: new DiscordComponentEmoji("♻️")),
            new DiscordButtonComponent(ButtonStyle.Secondary, Join2CreateCustomIds.ResetButton, "Reset", emoji: new DiscordComponentEmoji("🔄")),
        ]);

        return new DiscordMessageBuilder()
            .AddEmbed(embed.Build())
            .AddComponents(row1, row2, row3);
    }
}
