using DisCatSharp.ApplicationCommands;
using DisCatSharp.ApplicationCommands.Context;
using DisCatSharp.ApplicationCommands.EventArgs;
using DisCatSharp.ApplicationCommands.Exceptions;
using DisCatSharp.Entities;
using DisCatSharp.Enums;
using DragonsDev.Bot.Host.Discord.UI;

namespace DragonsDev.Bot.Host.Discord;

public sealed class SlashCommandErrorHandler(ILogger<SlashCommandErrorHandler> logger)
{
    public async Task HandleAsync(ApplicationCommandsExtension sender, SlashCommandErrorEventArgs args)
    {
        string commandName = args.Context.CommandName;
        DiscordEmbed embed;

        if (args.Exception is SlashExecutionChecksFailedException)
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
        else if (args.Exception is ArgumentException argEx)
        {
            logger.LogWarning(
                argEx,
                "Invalid argument for slash command '/{CommandName}' by user {UserId}.",
                commandName,
                args.Context.User.Id);

            embed = BotEmbeds.Warning("Invalid Input", argEx.Message).Build();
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
        }
        catch (Exception)
        {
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
}
