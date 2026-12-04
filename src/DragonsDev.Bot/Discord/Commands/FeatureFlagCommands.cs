using System.Text;
using DisCatSharp.ApplicationCommands;
using DisCatSharp.ApplicationCommands.Attributes;
using DisCatSharp.ApplicationCommands.Context;
using DisCatSharp.Entities;
using DisCatSharp.Enums;
using DragonsDev.Bot.Discord.Autocomplete;
using DragonsDev.Core.Entities;
using DragonsDev.Core.Metadata;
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
            string displayName = FeatureMetadata.GetDisplayName(flag.FeatureKey);
            sb.AppendLine($"• **{displayName}** (`{flag.FeatureKey}`, {scope}): {state}");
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
        [Autocomplete(typeof(FeatureKeyAutocompleteProvider))]
        [Option("feature", "Feature to inspect.", autocomplete: true)] string feature)
    {
        if (ctx.Guild is null)
        {
            await RespondEphemeralAsync(ctx, "This command can only be used in a server.");
            return;
        }

        string normalized = feature.Trim().ToLowerInvariant();
        string displayName = FeatureMetadata.GetDisplayName(normalized);
        bool enabled = await featureFlagService.IsEnabledAsync(normalized, ctx.Guild.Id);
        string state = enabled ? "✅ enabled" : "❌ disabled";
        await RespondEphemeralAsync(ctx, $"Feature **{displayName}** (`{normalized}`) is currently **{state}** on this server.");
    }

    [SlashCommand("set", "Enables or disables a feature override for this server.")]
    public async Task SetAsync(
        InteractionContext ctx,
        [Autocomplete(typeof(FeatureKeyAutocompleteProvider))]
        [Option("feature", "Feature to toggle.", autocomplete: true)] string feature,
        [Option("enabled", "Whether the feature should be enabled.")] bool enabled)
    {
        if (ctx.Guild is null)
        {
            await RespondEphemeralAsync(ctx, "This command can only be used in a server.");
            return;
        }

        FeatureFlag saved = await featureFlagService.SetFlagAsync(feature, enabled, ctx.Guild.Id);
        string displayName = FeatureMetadata.GetDisplayName(saved.FeatureKey);
        string state = saved.IsEnabled ? "✅ enabled" : "❌ disabled";
        await RespondEphemeralAsync(ctx, $"Server override for **{displayName}** (`{saved.FeatureKey}`) is now **{state}**.");
    }

    [SlashCommand("reset", "Clears this server's override so the global default applies.")]
    public async Task ResetAsync(
        InteractionContext ctx,
        [Autocomplete(typeof(FeatureKeyAutocompleteProvider))]
        [Option("feature", "Feature to reset.", autocomplete: true)] string feature)
    {
        if (ctx.Guild is null)
        {
            await RespondEphemeralAsync(ctx, "This command can only be used in a server.");
            return;
        }

        string normalized = feature.Trim().ToLowerInvariant();
        string displayName = FeatureMetadata.GetDisplayName(normalized);
        bool cleared = await featureFlagService.ClearOverrideAsync(normalized, ctx.Guild.Id);
        string message = cleared
            ? $"✅ Cleared server override for **{displayName}** (`{normalized}`)."
            : $"No server override was set for **{displayName}** (`{normalized}`).";

        await RespondEphemeralAsync(ctx, message);
    }

    private static Task RespondEphemeralAsync(InteractionContext ctx, string content)
        => ctx.CreateResponseAsync(
            InteractionResponseType.ChannelMessageWithSource,
            new DiscordInteractionResponseBuilder().WithContent(content).AsEphemeral());
}
