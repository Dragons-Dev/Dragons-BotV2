using DisCatSharp.ApplicationCommands;
using DisCatSharp.ApplicationCommands.Context;
using DisCatSharp.ApplicationCommands.EventArgs;
using DisCatSharp.ApplicationCommands.Exceptions;
using DisCatSharp.Entities;
using DisCatSharp.Enums;
using DragonsDev.Bot.Core.Exceptions;
using DragonsDev.Bot.Host.Discord.Checks;
using DragonsDev.Bot.Host.Discord.UI;
using DragonsDev.Bot.Host.Modules;

namespace DragonsDev.Bot.Host.Discord;

public sealed class SlashCommandErrorHandler(
    BotModuleRegistry moduleRegistry,
    ILogger<SlashCommandErrorHandler> logger)
{
    public async Task HandleAsync(ApplicationCommandsExtension sender, SlashCommandErrorEventArgs args)
    {
        string commandName = args.Context.CommandName;
        DiscordEmbed embed;

        if (args.Exception is SlashExecutionChecksFailedException checksEx)
        {
            RequireFeatureAttribute? featureCheck = checksEx.FailedChecks
                .OfType<RequireFeatureAttribute>()
                .FirstOrDefault();

            if (featureCheck is not null)
            {
                string displayName = moduleRegistry.GetDisplayName(featureCheck.FeatureKey);
                logger.LogInformation(
                    "Blocked slash command '/{CommandName}' because feature '{FeatureKey}' is disabled in guild {GuildId}.",
                    commandName,
                    featureCheck.FeatureKey,
                    args.Context.Guild?.Id);

                embed = BotEmbeds.Warning(
                        "Feature Disabled",
                        $"The **{displayName}** (`{featureCheck.FeatureKey}`) feature is currently disabled on this server.")
                    .Build();
            }
            else
            {
                logger.LogInformation(
                    "Permission/check failure for slash command '/{CommandName}' by user {UserId} in guild {GuildId}.",
                    commandName,
                    args.Context.User.Id,
                    args.Context.Guild?.Id);

                embed = BotEmbeds.Warning(
                        "Missing Permissions",
                        "You do not have the required permissions to run this command.")
                    .Build();
            }
        }
        else if (args.Exception is DomainValidationException validationEx)
        {
            logger.LogInformation(
                "Validation failure for slash command '/{CommandName}' by user {UserId}: {Message}",
                commandName,
                args.Context.User.Id,
                validationEx.Message);

            embed = BotEmbeds.Warning("Invalid Input", validationEx.Message).Build();
        }
        else
        {
            logger.LogError(
                args.Exception,
                "Unhandled exception executing slash command '/{CommandName}' for user {UserId} in guild {GuildId}.",
                commandName,
                args.Context.User.Id,
                args.Context.Guild?.Id);

            embed = BotEmbeds.Error(
                    "Command Failed",
                    "An unexpected error occurred while running this command. Please try again later.")
                .Build();
        }

        await TrySendEphemeralErrorAsync(args.Context, embed);
    }

    private async Task TrySendEphemeralErrorAsync(InteractionContext ctx, DiscordEmbed embed)
    {
        try
        {
            DiscordInteractionResponseBuilder response = new DiscordInteractionResponseBuilder()
                .AddEmbed(embed)
                .AsEphemeral();

            await ctx.CreateResponseAsync(InteractionResponseType.ChannelMessageWithSource, response);
            return;
        }
        catch (Exception)
        {
            // Interaction may already be deferred or acknowledged; fall through to edit/follow-up.
        }

        try
        {
            await ctx.EditResponseAsync(new DiscordWebhookBuilder().AddEmbed(embed));
            return;
        }
        catch (Exception)
        {
            // Fall through to follow-up if editing the original response is not possible.
        }

        try
        {
            await ctx.FollowUpAsync(new DiscordFollowupMessageBuilder()
                .AddEmbed(embed)
                .AsEphemeral());
        }
        catch (Exception followUpEx)
        {
            logger.LogDebug(followUpEx, "Failed to deliver ephemeral error embed for '/{CommandName}'.", ctx.CommandName);
        }
    }
}
