using DisCatSharp.Entities;
using DisCatSharp.Enums;
using DragonsDev.Bot.Core.Enums;
using DragonsDev.Bot.Core.Metadata;

namespace DragonsDev.Bot.Host.Discord.UI;

public static class DiscordSettingFormatter
{
    public static string FormatValue(SettingKey key, string rawValue)
    {
        SettingValueKind kind = SettingMetadata.Get(key).ValueKind;
        return kind switch
        {
            SettingValueKind.Role when ulong.TryParse(rawValue, out _) => $"<@&{rawValue}>",
            SettingValueKind.TextChannel
                or SettingValueKind.VoiceChannel
                or SettingValueKind.Category
                or SettingValueKind.AnyChannel
                when ulong.TryParse(rawValue, out _) => $"<#{rawValue}>",
            _ => $"`{rawValue}`",
        };
    }

    public static bool MatchesChannelKind(DiscordChannel channel, SettingValueKind kind)
        => kind switch
        {
            SettingValueKind.TextChannel => channel.Type is ChannelType.Text or ChannelType.News,
            SettingValueKind.VoiceChannel => channel.Type is ChannelType.Voice or ChannelType.Stage,
            SettingValueKind.Category => channel.Type == ChannelType.Category,
            SettingValueKind.AnyChannel => true,
            _ => false,
        };
}
