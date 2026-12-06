using DisCatSharp.ApplicationCommands;
using DisCatSharp.ApplicationCommands.Attributes;
using DisCatSharp.ApplicationCommands.Context;
using DisCatSharp.Entities;
using DisCatSharp.Enums;
using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Core.Enums;
using DragonsDev.Bot.Core.Metadata;
using DragonsDev.Bot.Core.Services;
using DragonsDev.Bot.Host.Discord.Autocomplete;
using DragonsDev.Bot.Host.Discord.UI;

namespace DragonsDev.Bot.Host.Discord.Commands;

[SlashCommandGroup(
    "settings",
    "Manage server-specific bot settings.",
    defaultMemberPermissions: (long)Permissions.ManageGuild,
    allowedContexts: [InteractionContextType.Guild])]
[ApplicationCommandRequireUserPermissions(Permissions.ManageGuild)]
public sealed class SettingsCommands(SettingsService settingsService) : ApplicationCommandsModule
{
    private const int MaxEmbedFields = 25;

    [SlashCommand("list", "Lists all configured settings for this server.")]
    public async Task ListAsync(InteractionContext ctx)
    {
        if (ctx.Guild is null)
        {
            await RespondAsync(ctx, BotEmbeds.Warning("Server Only", "This command can only be used in a server."));
            return;
        }

        IReadOnlyList<GuildSetting> settings = await settingsService.GetGuildSettingsAsync(ctx.Guild.Id);
        DiscordEmbedBuilder embed = BotEmbeds.Primary("⚙️ Server Settings", footer: ctx.Guild.Name);

        if (settings.Count == 0)
        {
            embed.WithDescription("No settings are configured for this server yet. Use `/settings set` to add one!");
        }
        else
        {
            foreach (GuildSetting setting in settings.Take(MaxEmbedFields))
            {
                string label = SettingMetadata.GetDisplayName(setting.Key);
                string formatted = DiscordSettingFormatter.FormatValue(setting.Key, setting.Value);
                embed.AddField(new DiscordEmbedField(label, formatted, inline: true));
            }
        }

        await RespondAsync(ctx, embed);
    }

    [SlashCommand("get", "Gets the current value of a server setting.")]
    public async Task GetAsync(
        InteractionContext ctx,
        [Autocomplete(typeof(SettingKeyAutocompleteProvider))]
        [Option("key", "The setting to inspect.", autocomplete: true)] string key)
    {
        if (ctx.Guild is null)
        {
            await RespondAsync(ctx, BotEmbeds.Warning("Server Only", "This command can only be used in a server."));
            return;
        }

        if (!SettingMetadata.TryParse(key, out SettingKey settingKey))
        {
            await RespondAsync(
                ctx,
                BotEmbeds.Warning("Unknown Setting", $"Unknown setting `{key}`. Please pick a value from the autocomplete list."));
            return;
        }

        string label = SettingMetadata.GetDisplayName(settingKey);
        string? value = await settingsService.GetValueAsync(ctx.Guild.Id, settingKey);
        string description = value is null
            ? $"**{label}** is not configured for this server."
            : $"**{label}** is set to {DiscordSettingFormatter.FormatValue(settingKey, value)}.";

        await RespondAsync(ctx, BotEmbeds.Info("Server Setting", description, ctx.Guild.Name));
    }

    [SlashCommand("set", "Sets or removes a server setting.")]
    public async Task SetAsync(
        InteractionContext ctx,
        [Autocomplete(typeof(SettingKeyAutocompleteProvider))]
        [Option("key", "The setting to update.", autocomplete: true)] string key,
        [Autocomplete(typeof(SettingValueAutocompleteProvider))]
        [Option("value", "Select a role, channel, text value, or remove.", autocomplete: true)] string value)
    {
        if (ctx.Guild is null)
        {
            await RespondAsync(ctx, BotEmbeds.Warning("Server Only", "This command can only be used in a server."));
            return;
        }

        if (!SettingMetadata.TryParse(key, out SettingKey settingKey))
        {
            await RespondAsync(
                ctx,
                BotEmbeds.Warning("Unknown Setting", $"Unknown setting `{key}`. Please pick a value from the autocomplete list."));
            return;
        }

        SettingDefinition definition = SettingMetadata.Get(settingKey);
        string trimmed = value.Trim();

        if (trimmed.Equals(SettingValueAutocompleteProvider.RemoveSentinel, StringComparison.OrdinalIgnoreCase)
            || trimmed.Equals(SettingValueAutocompleteProvider.RemoveLabel, StringComparison.OrdinalIgnoreCase))
        {
            bool removed = await settingsService.RemoveAsync(ctx.Guild.Id, settingKey);
            DiscordEmbedBuilder removeEmbed = removed
                ? BotEmbeds.Success("Setting Removed", $"Removed **{definition.DisplayName}**.", ctx.Guild.Name)
                : BotEmbeds.Info("Not Configured", $"**{definition.DisplayName}** was not configured.", ctx.Guild.Name);

            await RespondAsync(ctx, removeEmbed);
            return;
        }

        string? resolvedValue = ResolveSettingValue(ctx.Guild, definition.ValueKind, trimmed);
        if (resolvedValue is null)
        {
            await RespondAsync(
                ctx,
                BotEmbeds.Warning(
                    "Invalid Value",
                    $"Could not resolve `{trimmed}` for **{definition.DisplayName}**. Please pick a valid entry from the autocomplete list."));
            return;
        }

        await settingsService.SetValueAsync(ctx.Guild.Id, settingKey, resolvedValue);
        string formatted = DiscordSettingFormatter.FormatValue(settingKey, resolvedValue);
        await RespondAsync(
            ctx,
            BotEmbeds.Success("Setting Updated", $"Changed **{definition.DisplayName}** to {formatted}.", ctx.Guild.Name));
    }

    [SlashCommand("remove", "Removes a configured server setting.")]
    public async Task RemoveAsync(
        InteractionContext ctx,
        [Autocomplete(typeof(SettingKeyAutocompleteProvider))]
        [Option("key", "The setting to remove.", autocomplete: true)] string key)
    {
        if (ctx.Guild is null)
        {
            await RespondAsync(ctx, BotEmbeds.Warning("Server Only", "This command can only be used in a server."));
            return;
        }

        if (!SettingMetadata.TryParse(key, out SettingKey settingKey))
        {
            await RespondAsync(
                ctx,
                BotEmbeds.Warning("Unknown Setting", $"Unknown setting `{key}`. Please pick a value from the autocomplete list."));
            return;
        }

        string label = SettingMetadata.GetDisplayName(settingKey);
        bool removed = await settingsService.RemoveAsync(ctx.Guild.Id, settingKey);
        DiscordEmbedBuilder embed = removed
            ? BotEmbeds.Success("Setting Removed", $"Removed **{label}**.", ctx.Guild.Name)
            : BotEmbeds.Info("Not Configured", $"**{label}** was not configured.", ctx.Guild.Name);

        await RespondAsync(ctx, embed);
    }

    private static string? ResolveSettingValue(DiscordGuild guild, SettingValueKind kind, string input)
    {
        if (string.IsNullOrWhiteSpace(input))
        {
            return null;
        }

        if (kind == SettingValueKind.Text)
        {
            return input;
        }

        if (kind == SettingValueKind.Role)
        {
            if (ulong.TryParse(input, out ulong roleId) && guild.Roles.ContainsKey(roleId))
            {
                return roleId.ToString();
            }

            string cleanName = input.TrimStart('@');
            DiscordRole? role = guild.Roles.Values.FirstOrDefault(
                r => r.Name.Equals(cleanName, StringComparison.OrdinalIgnoreCase));
            return role?.Id.ToString();
        }

        if (ulong.TryParse(input, out ulong channelId)
            && guild.Channels.TryGetValue(channelId, out DiscordChannel? byId)
            && DiscordSettingFormatter.MatchesChannelKind(byId, kind))
        {
            return channelId.ToString();
        }

        string cleanChannel = input
            .Replace("🔊", string.Empty, StringComparison.Ordinal)
            .Replace("📁", string.Empty, StringComparison.Ordinal)
            .TrimStart('#', ' ');
        DiscordChannel? byName = guild.Channels.Values.FirstOrDefault(
            c => DiscordSettingFormatter.MatchesChannelKind(c, kind)
                 && c.Name.Equals(cleanChannel, StringComparison.OrdinalIgnoreCase));
        return byName?.Id.ToString();
    }

    private static Task RespondAsync(InteractionContext ctx, DiscordEmbedBuilder embed)
        => ctx.CreateResponseAsync(
            InteractionResponseType.ChannelMessageWithSource,
            new DiscordInteractionResponseBuilder().AddEmbed(embed.Build()).AsEphemeral());
}
