using System.Text;
using DisCatSharp.ApplicationCommands;
using DisCatSharp.ApplicationCommands.Attributes;
using DisCatSharp.ApplicationCommands.Context;
using DisCatSharp.Entities;
using DisCatSharp.Enums;
using DragonsDev.Core.Entities;
using DragonsDev.Core.Enums;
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
            sb.AppendLine($"• **{setting.Key}**: `{setting.Value}`");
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
        [Option("key", "The setting to inspect.")] SettingKey key)
    {
        if (ctx.Guild is null)
        {
            await RespondEphemeralAsync(ctx, "This command can only be used in a server.");
            return;
        }

        string? value = await settingsService.GetValueAsync(ctx.Guild.Id, key);
        string message = value is null
            ? $"Setting **{key}** is not set for this server."
            : $"Setting **{key}** is currently set to `{value}`.";

        await RespondEphemeralAsync(ctx, message);
    }

    [SlashCommand("set", "Sets or updates a server setting.")]
    public async Task SetAsync(
        InteractionContext ctx,
        [Option("key", "The setting to update.")] SettingKey key,
        [Option("value", "The new value to store.")] string value)
    {
        if (ctx.Guild is null)
        {
            await RespondEphemeralAsync(ctx, "This command can only be used in a server.");
            return;
        }

        string trimmed = value.Trim();
        if (string.IsNullOrEmpty(trimmed))
        {
            await RespondEphemeralAsync(ctx, "The setting value cannot be empty.");
            return;
        }

        await settingsService.SetValueAsync(ctx.Guild.Id, key, trimmed);
        await RespondEphemeralAsync(ctx, $"✅ Updated **{key}** to `{trimmed}`.");
    }

    [SlashCommand("remove", "Removes a configured server setting.")]
    public async Task RemoveAsync(
        InteractionContext ctx,
        [Option("key", "The setting to remove.")] SettingKey key)
    {
        if (ctx.Guild is null)
        {
            await RespondEphemeralAsync(ctx, "This command can only be used in a server.");
            return;
        }

        bool removed = await settingsService.RemoveAsync(ctx.Guild.Id, key);
        string message = removed
            ? $"✅ Removed setting **{key}**."
            : $"Setting **{key}** was not configured.";

        await RespondEphemeralAsync(ctx, message);
    }

    private static Task RespondEphemeralAsync(InteractionContext ctx, string content)
        => ctx.CreateResponseAsync(
            InteractionResponseType.ChannelMessageWithSource,
            new DiscordInteractionResponseBuilder().WithContent(content).AsEphemeral());
}
