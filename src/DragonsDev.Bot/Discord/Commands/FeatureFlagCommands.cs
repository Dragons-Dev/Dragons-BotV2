using System.Text;
using DisCatSharp.ApplicationCommands;
using DisCatSharp.ApplicationCommands.Attributes;
using DisCatSharp.ApplicationCommands.Context;
using DisCatSharp.Entities;
using DisCatSharp.Enums;
using DragonsDev.Core.Entities;
using DragonsDev.Core.Services;

namespace DragonsDev.Bot.Discord.Commands;

[SlashCommandGroup(
    "feature",
    "Inspect and toggle feature flags for this server.",
    allowedContexts: [InteractionContextType.Guild])]
[ApplicationCommandRequireUserPermissions(Permissions.ManageGuild)]
public sealed class FeatureFlagCommands(FeatureFlagService featureFlagService) : ApplicationCommandsModule
{
    [SlashCommand("list", "Lists configured global and server feature flags.")]
    public async Task ListAsync(InteractionContext ctx)
    {
        if (ctx.Guild is null)
        {
            await RespondEphemeralAsync(ctx, "This command can only be used in a server.");
            return;
        }

        IReadOnlyList<FeatureFlag> allFlags = await featureFlagService.GetAllAsync();
        List<FeatureFlag> relevant = allFlags
            .Where(f => f.GuildId is null || f.GuildId == ctx.Guild.Id)
            .OrderBy(f => f.FeatureKey)
            .ThenBy(f => f.GuildId.HasValue)
            .ToList();

        if (relevant.Count == 0)
        {
            await RespondEphemeralAsync(ctx, "No custom feature flags are configured (all features default to enabled).");
            return;
        }

        StringBuilder sb = new();
        foreach (FeatureFlag flag in relevant)
        {
            string scope = flag.GuildId.HasValue ? "Server" : "Global";
            string state = flag.IsEnabled ? "✅ Enabled" : "❌ Disabled";
            sb.AppendLine($"• `{flag.FeatureKey}` ({scope}): {state}");
        }

        DiscordEmbed embed = new DiscordEmbedBuilder()
            .WithTitle($"Feature Flags — {ctx.Guild.Name}")
            .WithDescription(sb.ToString())
            .WithColor(DiscordColor.Blurple)
            .WithTimestamp(DateTimeOffset.UtcNow)
            .Build();

        await ctx.CreateResponseAsync(
            InteractionResponseType.ChannelMessageWithSource,
            new DiscordInteractionResponseBuilder().AddEmbed(embed).AsEphemeral());
    }

    [SlashCommand("status", "Checks the effective status of a feature on this server.")]
    public async Task StatusAsync(
        InteractionContext ctx,
        [Option("feature", "Feature key (e.g. economy, modmail).")] string feature)
    {
        if (ctx.Guild is null)
        {
            await RespondEphemeralAsync(ctx, "This command can only be used in a server.");
            return;
        }

        bool enabled = await featureFlagService.IsEnabledAsync(feature, ctx.Guild.Id);
        string state = enabled ? "✅ enabled" : "❌ disabled";
        await RespondEphemeralAsync(ctx, $"Feature `{feature.Trim().ToLowerInvariant()}` is currently **{state}** on this server.");
    }

    [SlashCommand("set", "Enables or disables a feature override for this server.")]
    public async Task SetAsync(
        InteractionContext ctx,
        [Option("feature", "Feature key (e.g. economy, modmail).")] string feature,
        [Option("enabled", "Whether the feature should be enabled.")] bool enabled)
    {
        if (ctx.Guild is null)
        {
            await RespondEphemeralAsync(ctx, "This command can only be used in a server.");
            return;
        }

        FeatureFlag saved = await featureFlagService.SetFlagAsync(feature, enabled, ctx.Guild.Id);
        string state = saved.IsEnabled ? "✅ enabled" : "❌ disabled";
        await RespondEphemeralAsync(ctx, $"Server override for `{saved.FeatureKey}` is now **{state}**.");
    }

    [SlashCommand("reset", "Clears this server's override so the global default applies.")]
    public async Task ResetAsync(
        InteractionContext ctx,
        [Option("feature", "Feature key to reset.")] string feature)
    {
        if (ctx.Guild is null)
        {
            await RespondEphemeralAsync(ctx, "This command can only be used in a server.");
            return;
        }

        bool cleared = await featureFlagService.ClearOverrideAsync(feature, ctx.Guild.Id);
        string message = cleared
            ? $"✅ Cleared server override for `{feature.Trim().ToLowerInvariant()}`."
            : $"No server override was set for `{feature.Trim().ToLowerInvariant()}`.";

        await RespondEphemeralAsync(ctx, message);
    }

    private static Task RespondEphemeralAsync(InteractionContext ctx, string content)
        => ctx.CreateResponseAsync(
            InteractionResponseType.ChannelMessageWithSource,
            new DiscordInteractionResponseBuilder().WithContent(content).AsEphemeral());
}
