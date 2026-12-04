using System.Text;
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
        if (settings.Count == 0)
        {
            await RespondEphemeralAsync(ctx, "No settings are configured for this server yet.");
            return;
        }

        StringBuilder sb = new();
        foreach (GuildSetting setting in settings)
        {
            string label = SettingMetadata.GetDisplayName(setting.Key);
            sb.AppendLine($"• **{label}**: `{setting.Value}`");
        }

        DiscordEmbed embed = new DiscordEmbedBuilder()
            .WithTitle($"Server Settings — {ctx.Guild.Name}")
            .WithDescription(sb.ToString())
            .WithColor(DiscordColor.Blurple)
            .WithTimestamp(DateTimeOffset.UtcNow)
            .Build();

        await ctx.CreateResponseAsync(
            InteractionResponseType.ChannelMessageWithSource,
            new DiscordInteractionResponseBuilder().AddEmbed(embed).AsEphemeral());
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
            : $"Setting **{label}** is currently set to `{value}`.";

        await RespondEphemeralAsync(ctx, message);
    }

    [SlashCommand("set", "Sets or updates a server setting.")]
    public async Task SetAsync(
        InteractionContext ctx,
        [Autocomplete(typeof(SettingKeyAutocompleteProvider))]
        [Option("key", "The setting to update.", autocomplete: true)] string key,
        [Option("value", "The new value to store.")] string value)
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

        string trimmed = value.Trim();
        if (string.IsNullOrEmpty(trimmed))
        {
            await RespondEphemeralAsync(ctx, "The setting value cannot be empty.");
            return;
        }

        string label = SettingMetadata.GetDisplayName(settingKey);
        await settingsService.SetValueAsync(ctx.Guild.Id, settingKey, trimmed);
        await RespondEphemeralAsync(ctx, $"✅ Updated **{label}** to `{trimmed}`.");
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

    private static Task RespondEphemeralAsync(InteractionContext ctx, string content)
        => ctx.CreateResponseAsync(
            InteractionResponseType.ChannelMessageWithSource,
            new DiscordInteractionResponseBuilder().WithContent(content).AsEphemeral());
}
