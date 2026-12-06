using System.Text;
using DisCatSharp.ApplicationCommands;
using DisCatSharp.ApplicationCommands.Attributes;
using DisCatSharp.ApplicationCommands.Context;
using DisCatSharp.Entities;
using DisCatSharp.Enums;
using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Core.Services;
using DragonsDev.Bot.Host.Discord.Autocomplete;
using DragonsDev.Bot.Host.Discord.UI;
using DragonsDev.Bot.Host.Modules;

namespace DragonsDev.Bot.Host.Discord.Commands;

[SlashCommandGroup(
    "feature",
    "Inspect and toggle feature flags for this server.",
    defaultMemberPermissions: (long)Permissions.ManageGuild,
    allowedContexts: [InteractionContextType.Guild])]
[ApplicationCommandRequireUserPermissions(Permissions.ManageGuild)]
public sealed class FeatureFlagCommands(
    FeatureFlagService featureFlagService,
    BotModuleRegistry moduleRegistry) : ApplicationCommandsModule
{
    private const int MaxEmbedDescriptionLength = 3900;

    [SlashCommand("list", "Lists configured global and server feature flags.")]
    public async Task ListAsync(InteractionContext ctx)
    {
        if (ctx.Guild is null)
        {
            await RespondAsync(ctx, BotEmbeds.Warning("Server Only", "This command can only be used in a server."));
            return;
        }

        IReadOnlyList<FeatureFlag> relevant = await featureFlagService.GetForGuildAsync(ctx.Guild.Id);
        if (relevant.Count == 0)
        {
            await RespondAsync(
                ctx,
                BotEmbeds.Info(
                    "Feature Flags",
                    "No custom feature flags are configured (all features default to enabled).",
                    ctx.Guild.Name));
            return;
        }

        StringBuilder sb = new();
        foreach (FeatureFlag flag in relevant)
        {
            string scope = flag.GuildId.HasValue ? "Server" : "Global";
            string state = flag.IsEnabled ? "✅ Enabled" : "❌ Disabled";
            string displayName = moduleRegistry.GetDisplayName(flag.FeatureKey);
            string line = $"• **{displayName}** (`{flag.FeatureKey}`, {scope}): {state}\n";

            if (sb.Length + line.Length > MaxEmbedDescriptionLength)
            {
                sb.AppendLine("… *(truncated)*");
                break;
            }

            sb.Append(line);
        }

        await RespondAsync(ctx, BotEmbeds.Primary("🚩 Feature Flags", sb.ToString(), ctx.Guild.Name));
    }

    [SlashCommand("status", "Checks the effective status of a feature on this server.")]
    public async Task StatusAsync(
        InteractionContext ctx,
        [Autocomplete(typeof(FeatureKeyAutocompleteProvider))]
        [Option("feature", "Feature to inspect.", autocomplete: true)] string feature)
    {
        if (ctx.Guild is null)
        {
            await RespondAsync(ctx, BotEmbeds.Warning("Server Only", "This command can only be used in a server."));
            return;
        }

        string normalized = feature.Trim().ToLowerInvariant();
        string displayName = moduleRegistry.GetDisplayName(normalized);
        bool enabled = await featureFlagService.IsEnabledAsync(normalized, ctx.Guild.Id);
        string state = enabled ? "✅ Enabled" : "❌ Disabled";

        await RespondAsync(
            ctx,
            BotEmbeds.Info("Feature Status", $"**{displayName}** (`{normalized}`) is currently **{state}**.", ctx.Guild.Name));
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
            await RespondAsync(ctx, BotEmbeds.Warning("Server Only", "This command can only be used in a server."));
            return;
        }

        FeatureFlag saved = await featureFlagService.SetFlagAsync(feature, enabled, ctx.Guild.Id);
        string displayName = moduleRegistry.GetDisplayName(saved.FeatureKey);
        string state = saved.IsEnabled ? "✅ Enabled" : "❌ Disabled";

        await RespondAsync(
            ctx,
            BotEmbeds.Success(
                "Feature Updated",
                $"Server override for **{displayName}** (`{saved.FeatureKey}`) is now **{state}**.",
                ctx.Guild.Name));
    }

    [SlashCommand("reset", "Clears this server's override so the global default applies.")]
    public async Task ResetAsync(
        InteractionContext ctx,
        [Autocomplete(typeof(FeatureKeyAutocompleteProvider))]
        [Option("feature", "Feature to reset.", autocomplete: true)] string feature)
    {
        if (ctx.Guild is null)
        {
            await RespondAsync(ctx, BotEmbeds.Warning("Server Only", "This command can only be used in a server."));
            return;
        }

        string normalized = feature.Trim().ToLowerInvariant();
        string displayName = moduleRegistry.GetDisplayName(normalized);
        bool cleared = await featureFlagService.ClearOverrideAsync(normalized, ctx.Guild.Id);

        DiscordEmbedBuilder embed = cleared
            ? BotEmbeds.Success("Override Cleared", $"Cleared server override for **{displayName}** (`{normalized}`).", ctx.Guild.Name)
            : BotEmbeds.Info("No Override", $"No server override was set for **{displayName}** (`{normalized}`).", ctx.Guild.Name);

        await RespondAsync(ctx, embed);
    }

    private static Task RespondAsync(InteractionContext ctx, DiscordEmbedBuilder embed)
        => ctx.CreateResponseAsync(
            InteractionResponseType.ChannelMessageWithSource,
            new DiscordInteractionResponseBuilder().AddEmbed(embed.Build()).AsEphemeral());
}
