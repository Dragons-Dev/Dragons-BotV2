using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Core.Enums;
using DragonsDev.Bot.Core.Metadata;
using DragonsDev.Bot.Core.Services;

namespace DragonsDev.Bot.Host.Api;

public static class GuildSettingsEndpoints
{
    public sealed record UpdateSettingRequest(string Value);

    public sealed record UpdateFeatureFlagRequest(bool IsEnabled);

    public sealed record GuildSettingDto(
        string GuildId,
        string Key,
        string DisplayName,
        string Value,
        DateTimeOffset UpdatedAt);

    public sealed record GuildFeatureFlagDto(
        string GuildId,
        string FeatureKey,
        bool IsEnabled,
        DateTimeOffset? UpdatedAt = null);

    public static RouteGroupBuilder MapGuildSettingsEndpoints(this IEndpointRouteBuilder app)
    {
        RouteGroupBuilder group = app.MapGroup("/api/guilds/{guildId}");

        group.MapGet("/settings", async (
            string guildId,
            SettingsService settingsService,
            CancellationToken cancellationToken) =>
        {
            if (!TryParseSnowflake(guildId, out ulong parsedGuildId))
            {
                return Results.Problem(
                    title: "Invalid Guild ID",
                    detail: "Guild ID must be a valid positive Discord snowflake.",
                    statusCode: StatusCodes.Status400BadRequest);
            }

            IReadOnlyList<GuildSetting> settings = await settingsService.GetGuildSettingsAsync(
                parsedGuildId,
                cancellationToken);

            return Results.Ok(settings.Select(s => new GuildSettingDto(
                GuildId: s.GuildId.ToString(),
                Key: s.Key.ToString(),
                DisplayName: SettingMetadata.GetDisplayName(s.Key),
                Value: s.Value,
                UpdatedAt: s.UpdatedAt)));
        });

        group.MapPut("/settings/{key}", async (
            string guildId,
            string key,
            UpdateSettingRequest request,
            SettingsService settingsService,
            CancellationToken cancellationToken) =>
        {
            if (!TryParseSnowflake(guildId, out ulong parsedGuildId))
            {
                return Results.Problem(
                    title: "Invalid Guild ID",
                    detail: "Guild ID must be a valid positive Discord snowflake.",
                    statusCode: StatusCodes.Status400BadRequest);
            }

            if (!SettingMetadata.TryParse(key, out SettingKey settingKey))
            {
                return Results.Problem(
                    title: "Unknown Setting Key",
                    detail: $"Unknown setting key '{key}'.",
                    statusCode: StatusCodes.Status400BadRequest);
            }

            GuildSetting saved = await settingsService.SetValueAsync(
                parsedGuildId,
                settingKey,
                request.Value,
                cancellationToken);

            return Results.Ok(new GuildSettingDto(
                GuildId: saved.GuildId.ToString(),
                Key: saved.Key.ToString(),
                DisplayName: SettingMetadata.GetDisplayName(saved.Key),
                Value: saved.Value,
                UpdatedAt: saved.UpdatedAt));
        });

        group.MapDelete("/settings/{key}", async (
            string guildId,
            string key,
            SettingsService settingsService,
            CancellationToken cancellationToken) =>
        {
            if (!TryParseSnowflake(guildId, out ulong parsedGuildId))
            {
                return Results.Problem(
                    title: "Invalid Guild ID",
                    detail: "Guild ID must be a valid positive Discord snowflake.",
                    statusCode: StatusCodes.Status400BadRequest);
            }

            if (!SettingMetadata.TryParse(key, out SettingKey settingKey))
            {
                return Results.Problem(
                    title: "Unknown Setting Key",
                    detail: $"Unknown setting key '{key}'.",
                    statusCode: StatusCodes.Status400BadRequest);
            }

            bool removed = await settingsService.RemoveAsync(parsedGuildId, settingKey, cancellationToken);
            return removed ? Results.NoContent() : Results.NotFound();
        });

        group.MapGet("/features/{featureKey}", async (
            string guildId,
            string featureKey,
            FeatureFlagService featureFlagService,
            CancellationToken cancellationToken) =>
        {
            if (!TryParseSnowflake(guildId, out ulong parsedGuildId))
            {
                return Results.Problem(
                    title: "Invalid Guild ID",
                    detail: "Guild ID must be a valid positive Discord snowflake.",
                    statusCode: StatusCodes.Status400BadRequest);
            }

            bool isEnabled = await featureFlagService.IsEnabledAsync(featureKey, parsedGuildId, cancellationToken);
            return Results.Ok(new GuildFeatureFlagDto(
                GuildId: parsedGuildId.ToString(),
                FeatureKey: featureKey.Trim().ToLowerInvariant(),
                IsEnabled: isEnabled));
        });

        group.MapPut("/features/{featureKey}", async (
            string guildId,
            string featureKey,
            UpdateFeatureFlagRequest request,
            FeatureFlagService featureFlagService,
            CancellationToken cancellationToken) =>
        {
            if (!TryParseSnowflake(guildId, out ulong parsedGuildId))
            {
                return Results.Problem(
                    title: "Invalid Guild ID",
                    detail: "Guild ID must be a valid positive Discord snowflake.",
                    statusCode: StatusCodes.Status400BadRequest);
            }

            FeatureFlag saved = await featureFlagService.SetFlagAsync(
                featureKey,
                request.IsEnabled,
                parsedGuildId,
                cancellationToken);

            return Results.Ok(new GuildFeatureFlagDto(
                GuildId: parsedGuildId.ToString(),
                FeatureKey: saved.FeatureKey,
                IsEnabled: saved.IsEnabled,
                UpdatedAt: saved.UpdatedAt));
        });

        group.MapDelete("/features/{featureKey}", async (
            string guildId,
            string featureKey,
            FeatureFlagService featureFlagService,
            CancellationToken cancellationToken) =>
        {
            if (!TryParseSnowflake(guildId, out ulong parsedGuildId))
            {
                return Results.Problem(
                    title: "Invalid Guild ID",
                    detail: "Guild ID must be a valid positive Discord snowflake.",
                    statusCode: StatusCodes.Status400BadRequest);
            }

            bool cleared = await featureFlagService.ClearOverrideAsync(featureKey, parsedGuildId, cancellationToken);
            return cleared ? Results.NoContent() : Results.NotFound();
        });

        return group;
    }

    private static bool TryParseSnowflake(string? raw, out ulong id)
        => ulong.TryParse(raw, out id) && id > 0;
}
