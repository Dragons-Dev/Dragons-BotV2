using DisCatSharp.ApplicationCommands;
using DisCatSharp.ApplicationCommands.Context;
using DisCatSharp.ApplicationCommands.EventArgs;
using DisCatSharp.ApplicationCommands.Exceptions;
using DisCatSharp.Entities;
using DisCatSharp.Enums;

namespace DragonsDev.Bot.Discord;

public sealed class SlashCommandErrorHandler(ILogger<SlashCommandErrorHandler> logger)
{
    public async Task HandleAsync(ApplicationCommandsExtension sender, SlashCommandErrorEventArgs args)
    {
        string commandName = args.Context.CommandName;
        string userMessage;

        if (args.Exception is SlashExecutionChecksFailedException)
        {
            logger.LogInformation(
                "Permission/check failure for slash command '/{CommandName}' by user {UserId} in guild {GuildId}.",
                commandName,
                args.Context.User.Id,
                args.Context.Guild?.Id);

            userMessage = "You do not have the required permissions to run this command.";
        }
        else if (args.Exception is ArgumentException argEx)
        {
            logger.LogWarning(
                argEx,
                "Invalid argument for slash command '/{CommandName}' by user {UserId}.",
                commandName,
                args.Context.User.Id);

            userMessage = $"Invalid input: {argEx.Message}";
        }
        else
        {
            logger.LogError(
                args.Exception,
                "Unhandled exception executing slash command '/{CommandName}' for user {UserId} in guild {GuildId}.",
                commandName,
                args.Context.User.Id,
                args.Context.Guild?.Id);

            userMessage = "An unexpected error occurred while running this command. Please try again later.";
        }

        await TrySendEphemeralErrorAsync(args.Context, userMessage);
    }

    private async Task TrySendEphemeralErrorAsync(InteractionContext ctx, string message)
    {
        try
        {
            DiscordInteractionResponseBuilder response = new DiscordInteractionResponseBuilder()
                .WithContent($"⚠️ {message}")
                .AsEphemeral();

            await ctx.CreateResponseAsync(InteractionResponseType.ChannelMessageWithSource, response);
        }
        catch (Exception)
        {
            try
            {
                await ctx.FollowUpAsync(new DiscordFollowupMessageBuilder()
                    .WithContent($"⚠️ {message}")
                    .AsEphemeral());
            }
            catch (Exception followUpEx)
            {
                logger.LogDebug(followUpEx, "Failed to deliver ephemeral error message for '/{CommandName}'.", ctx.CommandName);
            }
        }
    }
}
