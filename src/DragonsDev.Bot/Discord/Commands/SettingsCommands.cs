using DisCatSharp.ApplicationCommands;
using DisCatSharp.ApplicationCommands.Attributes;
using DisCatSharp.ApplicationCommands.Context;
using DisCatSharp.Entities;
using DisCatSharp.Enums;
using DragonsDev.Bot.Discord.Autocomplete;
using DragonsDev.Core.Entities;
using DragonsDev.Core.Enums;
using DragonsDev.Core.Metadata;
using DragonsDev.Core.Services;

namespace DragonsDev.Bot.Discord.Commands;

[SlashCommandGroup(
    "settings",
    "Manage server-specific bot settings.",
    allowedContexts: [InteractionContextType.Guild])]
[ApplicationCommandRequireUserPermissions(Permissions.ManageGuild)]
public sealed class SettingsCommands(SettingsService settingsService) : ApplicationCommandsModule
{
    [SlashCommand("list", "Lists all configured settings for this server.")]
    public async Task ListAsync(InteractionContext ctx)
    {
        if (ctx.Guild is null)
        {
            await RespondEphemeralAsync(ctx, "This command can only be used in a server.");
            return;
        }

        IReadOnlyList<GuildSetting> settings = await settingsService.GetGuildSettingsAsync(ctx.Guild.Id);
        DiscordEmbedBuilder embed = new DiscordEmbedBuilder()
            .WithTitle($"Guild Settings — {ctx.Guild.Name}")
            .WithColor(DiscordColor.Orange)
            .WithTimestamp(DateTimeOffset.UtcNow);

        if (settings.Count == 0)
        {
            embed.WithDescription("No settings are configured for this server yet. Use `/settings set` to add one!");
        }
        else
        {
            foreach (GuildSetting setting in settings)
            {
                string label = SettingMetadata.GetDisplayName(setting.Key);
                string formatted = SettingMetadata.FormatDiscordValue(setting.Key, setting.Value);
                embed.AddField(new DiscordEmbedField(label, formatted, inline: true));
            }
        }

        await ctx.CreateResponseAsync(
            InteractionResponseType.ChannelMessageWithSource,
            new DiscordInteractionResponseBuilder().AddEmbed(embed.Build()).AsEphemeral());
    }

    [SlashCommand("get", "Gets the current value of a server setting.")]
    public async Task GetAsync(
        InteractionContext ctx,
        [Autocomplete(typeof(SettingKeyAutocompleteProvider))]
        [Option("key", "The setting to inspect.", autocomplete: true)] string key)
    {
        if (ctx.Guild is null)
        {
            await RespondEphemeralAsync(ctx, "This command can only be used in a server.");
            return;
        }

        if (!SettingMetadata.TryParse(key, out SettingKey settingKey))
        {
            await RespondEphemeralAsync(ctx, $"Unknown setting `{key}`. Please pick a value from the autocomplete list.");
            return;
        }

        string label = SettingMetadata.GetDisplayName(settingKey);
        string? value = await settingsService.GetValueAsync(ctx.Guild.Id, settingKey);
        string message = value is null
            ? $"Setting **{label}** is not set for this server."
            : $"Setting **{label}** is currently set to {SettingMetadata.FormatDiscordValue(settingKey, value)}.";

        await RespondEphemeralAsync(ctx, message);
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
            await RespondEphemeralAsync(ctx, "This command can only be used in a server.");
            return;
        }

        if (!SettingMetadata.TryParse(key, out SettingKey settingKey))
        {
            await RespondEphemeralAsync(ctx, $"Unknown setting `{key}`. Please pick a value from the autocomplete list.");
            return;
        }

        SettingDefinition definition = SettingMetadata.Get(settingKey);
        string trimmed = value.Trim();

        if (trimmed.Equals(SettingValueAutocompleteProvider.RemoveSentinel, StringComparison.OrdinalIgnoreCase)
            || trimmed.Equals(SettingValueAutocompleteProvider.RemoveLabel, StringComparison.OrdinalIgnoreCase))
        {
            bool removed = await settingsService.RemoveAsync(ctx.Guild.Id, settingKey);
            string desc = removed
                ? $"Removed **{definition.DisplayName}**!"
                : $"**{definition.DisplayName}** was not configured.";

            await RespondEmbedAsync(ctx, "Success", desc, DiscordColor.Green);
            return;
        }

        string? resolvedValue = ResolveSettingValue(ctx.Guild, definition.ValueKind, trimmed);
        if (resolvedValue is null)
        {
            await RespondEphemeralAsync(
                ctx,
                $"Could not resolve `{trimmed}` for **{definition.DisplayName}**. Please pick a valid entry from the autocomplete list.");
            return;
        }

        await settingsService.SetValueAsync(ctx.Guild.Id, settingKey, resolvedValue);
        string formatted = SettingMetadata.FormatDiscordValue(settingKey, resolvedValue);
        await RespondEmbedAsync(ctx, "Success", $"Changed **{definition.DisplayName}** to {formatted}!", DiscordColor.Green);
    }

    [SlashCommand("remove", "Removes a configured server setting.")]
    public async Task RemoveAsync(
        InteractionContext ctx,
        [Autocomplete(typeof(SettingKeyAutocompleteProvider))]
        [Option("key", "The setting to remove.", autocomplete: true)] string key)
    {
        if (ctx.Guild is null)
        {
            await RespondEphemeralAsync(ctx, "This command can only be used in a server.");
            return;
        }

        if (!SettingMetadata.TryParse(key, out SettingKey settingKey))
        {
            await RespondEphemeralAsync(ctx, $"Unknown setting `{key}`. Please pick a value from the autocomplete list.");
            return;
        }

        string label = SettingMetadata.GetDisplayName(settingKey);
        bool removed = await settingsService.RemoveAsync(ctx.Guild.Id, settingKey);
        string message = removed
            ? $"✅ Removed setting **{label}**."
            : $"Setting **{label}** was not configured.";

        await RespondEphemeralAsync(ctx, message);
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

        if (ulong.TryParse(input, out ulong channelId) && guild.Channels.ContainsKey(channelId))
        {
            return channelId.ToString();
        }

        string cleanChannel = input
            .Replace("🔊", string.Empty, StringComparison.Ordinal)
            .Replace("📁", string.Empty, StringComparison.Ordinal)
            .TrimStart('#', ' ');
        DiscordChannel? channel = guild.Channels.Values.FirstOrDefault(
            c => c.Name.Equals(cleanChannel, StringComparison.OrdinalIgnoreCase));
        return channel?.Id.ToString();
    }

    private static Task RespondEphemeralAsync(InteractionContext ctx, string content)
        => ctx.CreateResponseAsync(
            InteractionResponseType.ChannelMessageWithSource,
            new DiscordInteractionResponseBuilder().WithContent(content).AsEphemeral());

    private static Task RespondEmbedAsync(InteractionContext ctx, string title, string description, DiscordColor color)
    {
        DiscordEmbed embed = new DiscordEmbedBuilder()
            .WithTitle(title)
            .WithDescription(description)
            .WithColor(color)
            .Build();

        return ctx.CreateResponseAsync(
            InteractionResponseType.ChannelMessageWithSource,
            new DiscordInteractionResponseBuilder().AddEmbed(embed).AsEphemeral());
    }
}
