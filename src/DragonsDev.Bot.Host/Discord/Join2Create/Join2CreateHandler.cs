using DisCatSharp;
using DisCatSharp.Entities;
using DisCatSharp.Enums;
using DisCatSharp.EventArgs;
using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Core.Enums;
using DragonsDev.Bot.Core.Exceptions;
using DragonsDev.Bot.Core.Services;
using DragonsDev.Bot.Host.Discord.UI;

namespace DragonsDev.Bot.Host.Discord.Join2Create;

public sealed class Join2CreateHandler(
    Join2CreateService join2CreateService,
    SettingsService settingsService,
    FeatureFlagService featureFlagService,
    VoiceChannelSuffixProvider suffixProvider,
    ILogger<Join2CreateHandler> logger)
{
    private const Permissions OwnerVoicePermissions =
        Permissions.AccessChannels | Permissions.UseVoice | Permissions.MoveMembers;

    public async Task OnVoiceStateUpdatedAsync(DiscordClient sender, VoiceStateUpdateEventArgs args)
    {
        if (args.Guild is null || args.User.IsBot)
        {
            return;
        }

        DiscordChannel? beforeChannel = args.Before?.Channel;
        DiscordChannel? afterChannel = args.After?.Channel;
        if (beforeChannel?.Id == afterChannel?.Id)
        {
            return;
        }

        if (afterChannel is not null)
        {
            await HandleJoinAsync(args.Guild, args.User, afterChannel);
        }

        if (beforeChannel is not null)
        {
            await HandleLeaveAsync(args.Guild, beforeChannel);
        }
    }

    public async Task OnComponentInteractionCreatedAsync(DiscordClient sender, ComponentInteractionCreateEventArgs args)
    {
        string customId = args.Id;
        if (!customId.StartsWith(Join2CreateCustomIds.Prefix, StringComparison.Ordinal))
        {
            return;
        }

        if (args.Guild is null || args.User is not DiscordMember member)
        {
            await RespondEphemeralAsync(args.Interaction, BotEmbeds.Warning("Server Only", "This control can only be used in a server."));
            return;
        }

        DiscordChannel? voiceChannel = member.VoiceState?.Channel;
        if (voiceChannel is null || voiceChannel.Id != args.Channel.Id)
        {
            await RespondEphemeralAsync(
                args.Interaction,
                BotEmbeds.Warning("Not In Channel", "You must be connected to this voice channel to change its settings."));
            return;
        }

        TempVoiceChannel? tempChannel = await join2CreateService.GetAsync(voiceChannel.Id);
        if (tempChannel is null)
        {
            await RespondEphemeralAsync(
                args.Interaction,
                BotEmbeds.Warning("Not Temporary", "This channel is not managed by Join2Create."));
            return;
        }

        bool isClaim = customId == Join2CreateCustomIds.ClaimButton;
        if (!isClaim && member.Id != tempChannel.OwnerId)
        {
            await RespondEphemeralAsync(
                args.Interaction,
                BotEmbeds.Warning("Not Channel Owner", $"Only <@{tempChannel.OwnerId}> can change settings for this channel."));
            return;
        }

        try
        {
            switch (customId)
            {
                case Join2CreateCustomIds.RenameButton:
                    await OpenRenameModalAsync(args.Interaction, voiceChannel.Name);
                    break;
                case Join2CreateCustomIds.LimitButton:
                    await OpenLimitModalAsync(args.Interaction);
                    break;
                case Join2CreateCustomIds.BitrateButton:
                    await OpenBitrateModalAsync(args.Interaction, GetMaxBitrateKbps(args.Guild));
                    break;
                case Join2CreateCustomIds.ClaimButton:
                    await HandleClaimAsync(args.Interaction, member, voiceChannel, tempChannel);
                    break;
                case Join2CreateCustomIds.BanUserButton:
                    await PromptUserSelectAsync(args.Interaction, Join2CreateCustomIds.BanUserSelect, "Select users to ban from this voice channel.");
                    break;
                case Join2CreateCustomIds.UnbanUserButton:
                    await PromptUserSelectAsync(args.Interaction, Join2CreateCustomIds.UnbanUserSelect, "Select users to unban from this voice channel.");
                    break;
                case Join2CreateCustomIds.BanRoleButton:
                    await PromptRoleSelectAsync(args.Interaction, Join2CreateCustomIds.BanRoleSelect, "Select roles to ban from this voice channel.");
                    break;
                case Join2CreateCustomIds.UnbanRoleButton:
                    await PromptRoleSelectAsync(args.Interaction, Join2CreateCustomIds.UnbanRoleSelect, "Select roles to unban from this voice channel.");
                    break;
                case Join2CreateCustomIds.ResetButton:
                    await HandleResetPermissionsAsync(args.Interaction, args.Guild, voiceChannel, tempChannel);
                    break;
                case Join2CreateCustomIds.BanUserSelect:
                    await HandleUserBanToggleAsync(args.Interaction, args.Guild, voiceChannel, args.Values, banning: true);
                    break;
                case Join2CreateCustomIds.UnbanUserSelect:
                    await HandleUserBanToggleAsync(args.Interaction, args.Guild, voiceChannel, args.Values, banning: false);
                    break;
                case Join2CreateCustomIds.BanRoleSelect:
                    await HandleRoleBanToggleAsync(args.Interaction, args.Guild, voiceChannel, args.Values, banning: true);
                    break;
                case Join2CreateCustomIds.UnbanRoleSelect:
                    await HandleRoleBanToggleAsync(args.Interaction, args.Guild, voiceChannel, args.Values, banning: false);
                    break;
            }
        }
        catch (DomainValidationException ex)
        {
            await RespondEphemeralAsync(args.Interaction, BotEmbeds.Warning("Invalid Input", ex.Message));
        }
        catch (Exception ex)
        {
            logger.LogError(ex, "Error handling Join2Create component '{CustomId}' in channel {ChannelId}.", customId, voiceChannel.Id);
            await RespondEphemeralAsync(args.Interaction, BotEmbeds.Error("Action Failed", "Could not update the voice channel."));
        }
    }

    public async Task OnInteractionCreatedAsync(DiscordClient sender, InteractionCreateEventArgs args)
    {
        if (args.Interaction.Type != InteractionType.ModalSubmit)
        {
            return;
        }

        string? customId = args.Interaction.Data?.CustomId;
        if (string.IsNullOrEmpty(customId) || !customId.StartsWith(Join2CreateCustomIds.Prefix, StringComparison.Ordinal))
        {
            return;
        }

        if (args.Interaction.Guild is null
            || args.Interaction.User is not DiscordMember member
            || args.Interaction.Channel is null)
        {
            return;
        }

        DiscordChannel? voiceChannel = member.VoiceState?.Channel;
        if (voiceChannel is null || voiceChannel.Id != args.Interaction.Channel.Id)
        {
            await RespondEphemeralAsync(
                args.Interaction,
                BotEmbeds.Warning("Not In Channel", "You must stay in the voice channel to apply changes."));
            return;
        }

        TempVoiceChannel? tempChannel = await join2CreateService.GetAsync(voiceChannel.Id);
        if (tempChannel is null || tempChannel.OwnerId != member.Id)
        {
            await RespondEphemeralAsync(
                args.Interaction,
                BotEmbeds.Warning("Not Channel Owner", "Only the channel owner can apply these changes."));
            return;
        }

        try
        {
            switch (customId)
            {
                case Join2CreateCustomIds.RenameModal:
                    await HandleRenameModalSubmitAsync(args.Interaction, voiceChannel);
                    break;
                case Join2CreateCustomIds.LimitModal:
                    await HandleLimitModalSubmitAsync(args.Interaction, voiceChannel);
                    break;
                case Join2CreateCustomIds.BitrateModal:
                    await HandleBitrateModalSubmitAsync(args.Interaction, args.Interaction.Guild, voiceChannel);
                    break;
            }
        }
        catch (DomainValidationException ex)
        {
            await RespondEphemeralAsync(args.Interaction, BotEmbeds.Warning("Invalid Input", ex.Message));
        }
        catch (Exception ex)
        {
            logger.LogError(ex, "Error handling Join2Create modal '{CustomId}' in channel {ChannelId}.", customId, voiceChannel.Id);
            await RespondEphemeralAsync(args.Interaction, BotEmbeds.Error("Update Failed", "Could not apply the requested change."));
        }
    }

    private async Task HandleJoinAsync(DiscordGuild guild, DiscordUser user, DiscordChannel triggerChannel)
    {
        if (!await featureFlagService.IsEnabledAsync("join2create", guild.Id))
        {
            return;
        }

        string? configuredChannelId = await settingsService.GetValueAsync(guild.Id, SettingKey.Join2CreateChannel);
        if (!ulong.TryParse(configuredChannelId, out ulong triggerId) || triggerChannel.Id != triggerId)
        {
            return;
        }

        DiscordMember member = user as DiscordMember ?? await guild.GetMemberAsync(user.Id);
        VoiceChannelSuffix suffix = suffixProvider.PickRandom();
        string channelName = Join2CreateService.BuildChannelName(
            member.DisplayName,
            suffix.Suffix,
            suffix.AppendPossessiveS);

        List<DiscordOverwriteBuilder> overwrites = await BuildInitialOverwritesAsync(guild, triggerChannel, member);

        DiscordChannel created;
        try
        {
            created = await guild.CreateVoiceChannelAsync(
                name: channelName,
                parent: triggerChannel.Parent,
                userLimit: 25,
                overwrites: overwrites,
                reason: "Join2Create");
        }
        catch (Exception ex)
        {
            logger.LogError(ex, "Failed to create Join2Create voice channel in guild {GuildId}.", guild.Id);
            return;
        }

        try
        {
            await join2CreateService.RegisterAsync(guild.Id, created.Id, member.Id, triggerChannel.Id);
        }
        catch (Exception ex)
        {
            logger.LogError(ex, "Failed to persist Join2Create channel {ChannelId}; rolling back channel.", created.Id);
            await TryDeleteChannelAsync(created, "Join2Create-Rollback");
            return;
        }

        try
        {
            await member.PlaceInAsync(created);
        }
        catch (Exception ex)
        {
            logger.LogWarning(ex, "Could not move member {UserId} into Join2Create channel {ChannelId}.", member.Id, created.Id);
        }

        try
        {
            await created.SendMessageAsync(VoiceBoardBuilder.BuildMessage(member));
        }
        catch (Exception ex)
        {
            logger.LogWarning(ex, "Could not post Voice Board in Join2Create channel {ChannelId}.", created.Id);
        }
    }

    private async Task HandleLeaveAsync(DiscordGuild guild, DiscordChannel leftChannel)
    {
        TempVoiceChannel? tracked = await join2CreateService.GetAsync(leftChannel.Id);
        if (tracked is null)
        {
            return;
        }

        bool hasHumanMembers = leftChannel.Users.Any(u => !u.IsBot);
        if (hasHumanMembers)
        {
            return;
        }

        await join2CreateService.RemoveAsync(leftChannel.Id);
        await TryDeleteChannelAsync(leftChannel, "Join2Delete");
        logger.LogDebug("Deleted empty Join2Create channel '{ChannelName}' ({ChannelId}) in guild {GuildId}.", leftChannel.Name, leftChannel.Id, guild.Id);
    }

    private async Task<List<DiscordOverwriteBuilder>> BuildInitialOverwritesAsync(
        DiscordGuild guild,
        DiscordChannel triggerChannel,
        DiscordMember? owner)
    {
        Dictionary<(OverwriteType, ulong), DiscordOverwriteBuilder> map = [];

        foreach (DiscordOverwrite existing in triggerChannel.PermissionOverwrites)
        {
            DiscordOverwriteBuilder builder = existing.Type == OverwriteType.Role && guild.Roles.TryGetValue(existing.Id, out DiscordRole? role)
                ? new DiscordOverwriteBuilder(role)
                : existing.Type == OverwriteType.Member && guild.Members.TryGetValue(existing.Id, out DiscordMember? mem)
                    ? new DiscordOverwriteBuilder(mem)
                    : null!;

            if (builder is not null)
            {
                builder.Allow(existing.Allowed).Deny(existing.Denied);
                map[(existing.Type, existing.Id)] = builder;
            }
        }

        string? teamRoleSetting = await settingsService.GetValueAsync(guild.Id, SettingKey.TeamRole);
        if (ulong.TryParse(teamRoleSetting, out ulong teamRoleId)
            && guild.Roles.TryGetValue(teamRoleId, out DiscordRole? teamRole))
        {
            AddOrMergeAllow(map, OverwriteType.Role, teamRole.Id, () => new DiscordOverwriteBuilder(teamRole), OwnerVoicePermissions);
        }

        if (owner is not null)
        {
            AddOrMergeAllow(map, OverwriteType.Member, owner.Id, () => new DiscordOverwriteBuilder(owner), OwnerVoicePermissions);
        }

        return map.Values.ToList();
    }

    private static void AddOrMergeAllow(
        Dictionary<(OverwriteType, ulong), DiscordOverwriteBuilder> map,
        OverwriteType type,
        ulong targetId,
        Func<DiscordOverwriteBuilder> factory,
        Permissions allow)
    {
        if (!map.TryGetValue((type, targetId), out DiscordOverwriteBuilder? builder))
        {
            builder = factory();
            map[(type, targetId)] = builder;
        }

        builder.Allow(allow);
    }

    private static Task OpenRenameModalAsync(DiscordInteraction interaction, string currentName)
    {
        DiscordInteractionModalBuilder modal = new DiscordInteractionModalBuilder()
            .WithCustomId(Join2CreateCustomIds.RenameModal)
            .WithTitle("Rename Voice Channel")
            .AddLabelComponent(
                new DiscordLabelComponent("New channel name")
                    .WithTextComponent(new DiscordTextInputComponent(
                        TextComponentStyle.Small,
                        customId: Join2CreateCustomIds.RenameInput,
                        placeholder: currentName,
                        maxLength: Join2CreateService.MaxChannelNameLength,
                        required: true)));

        return interaction.CreateInteractionModalResponseAsync(modal);
    }

    private static Task OpenLimitModalAsync(DiscordInteraction interaction)
    {
        DiscordInteractionModalBuilder modal = new DiscordInteractionModalBuilder()
            .WithCustomId(Join2CreateCustomIds.LimitModal)
            .WithTitle("Set User Limit")
            .AddLabelComponent(
                new DiscordLabelComponent("Member limit (0 = unlimited, max 99)")
                    .WithTextComponent(new DiscordTextInputComponent(
                        TextComponentStyle.Small,
                        customId: Join2CreateCustomIds.LimitInput,
                        placeholder: "0-99",
                        maxLength: 2,
                        required: true)));

        return interaction.CreateInteractionModalResponseAsync(modal);
    }

    private static Task OpenBitrateModalAsync(DiscordInteraction interaction, int maxBitrateKbps)
    {
        DiscordInteractionModalBuilder modal = new DiscordInteractionModalBuilder()
            .WithCustomId(Join2CreateCustomIds.BitrateModal)
            .WithTitle("Change Bitrate")
            .AddLabelComponent(
                new DiscordLabelComponent($"Bitrate in kbps (8-{maxBitrateKbps})")
                    .WithTextComponent(new DiscordTextInputComponent(
                        TextComponentStyle.Small,
                        customId: Join2CreateCustomIds.BitrateInput,
                        placeholder: $"8-{maxBitrateKbps}",
                        maxLength: 4,
                        required: true)));

        return interaction.CreateInteractionModalResponseAsync(modal);
    }

    private async Task HandleRenameModalSubmitAsync(DiscordInteraction interaction, DiscordChannel voiceChannel)
    {
        string? newName = ExtractModalInput(interaction, Join2CreateCustomIds.RenameInput)?.Trim();
        if (string.IsNullOrWhiteSpace(newName))
        {
            throw new DomainValidationException("Channel name cannot be empty.");
        }

        if (newName.Length > Join2CreateService.MaxChannelNameLength)
        {
            newName = newName[..Join2CreateService.MaxChannelNameLength];
        }

        await voiceChannel.ModifyAsync(m => m.Name = newName);
        await RespondEphemeralAsync(interaction, BotEmbeds.Success("Channel Renamed", $"Renamed voice channel to **{newName}**."));
    }

    private async Task HandleLimitModalSubmitAsync(DiscordInteraction interaction, DiscordChannel voiceChannel)
    {
        string? raw = ExtractModalInput(interaction, Join2CreateCustomIds.LimitInput);
        if (!int.TryParse(raw, out int parsed))
        {
            throw new DomainValidationException("Please enter a valid number between 0 and 99.");
        }

        int limit = Join2CreateService.ValidateUserLimit(parsed);
        await voiceChannel.ModifyAsync(m => m.UserLimit = limit);
        string display = limit == 0 ? "unlimited" : limit.ToString();
        await RespondEphemeralAsync(interaction, BotEmbeds.Success("User Limit Updated", $"Set user limit to **{display}**."));
    }

    private async Task HandleBitrateModalSubmitAsync(
        DiscordInteraction interaction,
        DiscordGuild guild,
        DiscordChannel voiceChannel)
    {
        int maxKbps = GetMaxBitrateKbps(guild);
        string? raw = ExtractModalInput(interaction, Join2CreateCustomIds.BitrateInput);
        if (!int.TryParse(raw, out int parsed))
        {
            throw new DomainValidationException($"Please enter a valid number between 8 and {maxKbps}.");
        }

        int kbps = Join2CreateService.ValidateBitrateKbps(parsed, maxKbps);
        await voiceChannel.ModifyAsync(m => m.Bitrate = kbps * 1000);
        await RespondEphemeralAsync(interaction, BotEmbeds.Success("Bitrate Updated", $"Set bitrate to **{kbps} kbps**."));
    }

    private async Task HandleClaimAsync(
        DiscordInteraction interaction,
        DiscordMember claimant,
        DiscordChannel voiceChannel,
        TempVoiceChannel tempChannel)
    {
        if (claimant.Id == tempChannel.OwnerId)
        {
            await RespondEphemeralAsync(interaction, BotEmbeds.Info("Already Owner", "You already own this voice channel."));
            return;
        }

        bool ownerStillPresent = voiceChannel.Users.Any(u => u.Id == tempChannel.OwnerId);
        if (ownerStillPresent)
        {
            await RespondEphemeralAsync(
                interaction,
                BotEmbeds.Warning("Owner Still Present", $"<@{tempChannel.OwnerId}> is still in this channel."));
            return;
        }

        await join2CreateService.TransferOwnershipAsync(voiceChannel.Id, claimant.Id);
        await voiceChannel.AddOverwriteAsync(claimant, allow: OwnerVoicePermissions, reason: "Join2Create ownership claimed");
        await RespondEphemeralAsync(interaction, BotEmbeds.Success("Ownership Claimed", "You are now the owner of this voice channel."));
    }

    private static Task PromptUserSelectAsync(DiscordInteraction interaction, string customId, string placeholder)
    {
        DiscordUserSelectComponent select = new(placeholder, customId: customId, minOptions: 1, maxOptions: 10);
        return interaction.CreateResponseAsync(
            InteractionResponseType.ChannelMessageWithSource,
            new DiscordInteractionResponseBuilder()
                .AddEmbed(BotEmbeds.Info("Select Users", placeholder).Build())
                .AddComponents(select)
                .AsEphemeral());
    }

    private static Task PromptRoleSelectAsync(DiscordInteraction interaction, string customId, string placeholder)
    {
        DiscordRoleSelectComponent select = new(placeholder, customId: customId, minOptions: 1, maxOptions: 10);
        return interaction.CreateResponseAsync(
            InteractionResponseType.ChannelMessageWithSource,
            new DiscordInteractionResponseBuilder()
                .AddEmbed(BotEmbeds.Info("Select Roles", placeholder).Build())
                .AddComponents(select)
                .AsEphemeral());
    }

    private async Task HandleUserBanToggleAsync(
        DiscordInteraction interaction,
        DiscordGuild guild,
        DiscordChannel voiceChannel,
        string[] selectedIds,
        bool banning)
    {
        List<string> mentions = [];
        foreach (string rawId in selectedIds)
        {
            if (!ulong.TryParse(rawId, out ulong userId) || userId == interaction.User.Id)
            {
                continue;
            }

            if (!guild.Members.TryGetValue(userId, out DiscordMember? target))
            {
                continue;
            }

            if (banning)
            {
                await voiceChannel.AddOverwriteAsync(target, deny: Permissions.AccessChannels | Permissions.UseVoice, reason: "Join2Create user ban");
                if (target.VoiceState?.Channel?.Id == voiceChannel.Id)
                {
                    await target.DisconnectFromVoiceAsync();
                }
            }
            else
            {
                await voiceChannel.DeleteOverwriteAsync(target, reason: "Join2Create user unban");
            }

            mentions.Add(target.Mention);
        }

        string action = banning ? "Banned" : "Unbanned";
        string body = mentions.Count > 0
            ? $"{action} {string.Join(", ", mentions)}."
            : "No eligible users were modified.";

        await RespondEphemeralAsync(interaction, BotEmbeds.Success($"Users {action}", body));
    }

    private async Task HandleRoleBanToggleAsync(
        DiscordInteraction interaction,
        DiscordGuild guild,
        DiscordChannel voiceChannel,
        string[] selectedIds,
        bool banning)
    {
        string? teamRoleSetting = await settingsService.GetValueAsync(guild.Id, SettingKey.TeamRole);
        ulong.TryParse(teamRoleSetting, out ulong teamRoleId);

        List<string> mentions = [];
        foreach (string rawId in selectedIds)
        {
            if (!ulong.TryParse(rawId, out ulong roleId))
            {
                continue;
            }

            if (banning && teamRoleId > 0 && roleId == teamRoleId)
            {
                continue;
            }

            if (!guild.Roles.TryGetValue(roleId, out DiscordRole? role))
            {
                continue;
            }

            if (banning)
            {
                await voiceChannel.AddOverwriteAsync(role, deny: Permissions.AccessChannels | Permissions.UseVoice, reason: "Join2Create role ban");
            }
            else
            {
                await voiceChannel.DeleteOverwriteAsync(role, reason: "Join2Create role unban");
            }

            mentions.Add(role.Mention);
        }

        string action = banning ? "Banned" : "Unbanned";
        string body = mentions.Count > 0
            ? $"{action} {string.Join(", ", mentions)}."
            : "No eligible roles were modified (the configured Team Role cannot be banned).";

        await RespondEphemeralAsync(interaction, BotEmbeds.Success($"Roles {action}", body));
    }

    private async Task HandleResetPermissionsAsync(
        DiscordInteraction interaction,
        DiscordGuild guild,
        DiscordChannel voiceChannel,
        TempVoiceChannel tempChannel)
    {
        if (!guild.Channels.TryGetValue(tempChannel.DerivedChannelId, out DiscordChannel? triggerChannel))
        {
            await RespondEphemeralAsync(
                interaction,
                BotEmbeds.Warning("Trigger Channel Missing", "Could not find the original Join2Create channel to reset permissions."));
            return;
        }

        guild.Members.TryGetValue(tempChannel.OwnerId, out DiscordMember? owner);
        List<DiscordOverwriteBuilder> overwrites = await BuildInitialOverwritesAsync(guild, triggerChannel, owner);
        await voiceChannel.ModifyAsync(m => m.PermissionOverwrites = overwrites);

        await RespondEphemeralAsync(
            interaction,
            BotEmbeds.Success("Permissions Reset", $"Reset permissions to match {triggerChannel.Mention}."));
    }

    private static string? ExtractModalInput(DiscordInteraction interaction, string inputCustomId)
    {
        IEnumerable<DiscordComponent>? modalComponents = interaction.Data?.ModalComponents;
        if (modalComponents is null)
        {
            return null;
        }

        foreach (DiscordLabelComponent label in modalComponents.OfType<DiscordLabelComponent>())
        {
            if (label.Component is DiscordTextInputComponent textInput
                && string.Equals(textInput.CustomId, inputCustomId, StringComparison.Ordinal))
            {
                return textInput.Value;
            }
        }

        return null;
    }

    private static int GetMaxBitrateKbps(DiscordGuild guild)
        => guild.PremiumTier switch
        {
            PremiumTier.TierOne => 128,
            PremiumTier.TierTwo => 256,
            PremiumTier.TierThree => 384,
            _ => 96,
        };

    private async Task TryDeleteChannelAsync(DiscordChannel channel, string reason)
    {
        try
        {
            await channel.DeleteAsync(reason);
        }
        catch (Exception ex)
        {
            logger.LogWarning(ex, "Could not delete Join2Create channel {ChannelId}.", channel.Id);
        }
    }

    private static Task RespondEphemeralAsync(DiscordInteraction interaction, DiscordEmbedBuilder embed)
        => interaction.CreateResponseAsync(
            InteractionResponseType.ChannelMessageWithSource,
            new DiscordInteractionResponseBuilder().AddEmbed(embed.Build()).AsEphemeral());
}
