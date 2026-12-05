using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Core.Enums;
using DragonsDev.Bot.Core.Metadata;
using DragonsDev.Bot.Core.Services;

namespace DragonsDev.Bot.Host.Api;

public static class GuildSettingsEndpoints
{
    public sealed record UpdateSettingRequest(string Value);

    public sealed record UpdateFeatureFlagRequest(bool IsEnabled);

    public static RouteGroupBuilder MapGuildSettingsEndpoints(this IEndpointRouteBuilder app)
    {
        RouteGroupBuilder group = app.MapGroup("/api/guilds/{guildId:long}");

        group.MapGet("/settings", async (
            long guildId,
            SettingsService settingsService,
            CancellationToken cancellationToken) =>
        {
            if (guildId <= 0)
            {
                return Results.BadRequest(new { error = "Guild ID must be a positive integer." });
            }

            IReadOnlyList<GuildSetting> settings = await settingsService.GetGuildSettingsAsync(
                (ulong)guildId,
                cancellationToken);

            return Results.Ok(settings.Select(s => new
            {
                key = s.Key.ToString(),
                displayName = SettingMetadata.GetDisplayName(s.Key),
                value = s.Value,
                updatedAt = s.UpdatedAt,
            }));
        });

        group.MapPut("/settings/{key}", async (
            long guildId,
            string key,
            UpdateSettingRequest request,
            SettingsService settingsService,
            CancellationToken cancellationToken) =>
        {
            if (guildId <= 0)
            {
                return Results.BadRequest(new { error = "Guild ID must be a positive integer." });
            }

            if (!Enum.TryParse(key, ignoreCase: true, out SettingKey settingKey) || !Enum.IsDefined(settingKey))
            {
                return Results.BadRequest(new { error = $"Unknown setting key '{key}'." });
            }

            if (string.IsNullOrWhiteSpace(request.Value))
            {
                return Results.BadRequest(new { error = "Setting value cannot be empty." });
            }

            GuildSetting saved = await settingsService.SetValueAsync(
                (ulong)guildId,
                settingKey,
                request.Value.Trim(),
                cancellationToken);

            return Results.Ok(new
            {
                key = saved.Key.ToString(),
                value = saved.Value,
                updatedAt = saved.UpdatedAt,
            });
        });

        group.MapDelete("/settings/{key}", async (
            long guildId,
            string key,
            SettingsService settingsService,
            CancellationToken cancellationToken) =>
        {
            if (guildId <= 0)
            {
                return Results.BadRequest(new { error = "Guild ID must be a positive integer." });
            }

            if (!Enum.TryParse(key, ignoreCase: true, out SettingKey settingKey) || !Enum.IsDefined(settingKey))
            {
                return Results.BadRequest(new { error = $"Unknown setting key '{key}'." });
            }

            bool removed = await settingsService.RemoveAsync((ulong)guildId, settingKey, cancellationToken);
            return removed ? Results.NoContent() : Results.NotFound();
        });

        group.MapGet("/features/{featureKey}", async (
            long guildId,
            string featureKey,
            FeatureFlagService featureFlagService,
            CancellationToken cancellationToken) =>
        {
            if (guildId <= 0 || string.IsNullOrWhiteSpace(featureKey))
            {
                return Results.BadRequest(new { error = "Valid guild ID and feature key are required." });
            }

            bool isEnabled = await featureFlagService.IsEnabledAsync(featureKey, (ulong)guildId, cancellationToken);
            return Results.Ok(new
            {
                guildId = (ulong)guildId,
                featureKey = featureKey.Trim().ToLowerInvariant(),
                isEnabled,
            });
        });

        group.MapPut("/features/{featureKey}", async (
            long guildId,
            string featureKey,
            UpdateFeatureFlagRequest request,
            FeatureFlagService featureFlagService,
            CancellationToken cancellationToken) =>
        {
            if (guildId <= 0 || string.IsNullOrWhiteSpace(featureKey))
            {
                return Results.BadRequest(new { error = "Valid guild ID and feature key are required." });
            }

            FeatureFlag saved = await featureFlagService.SetFlagAsync(
                featureKey,
                request.IsEnabled,
                (ulong)guildId,
                cancellationToken);

            return Results.Ok(new
            {
                guildId = saved.GuildId,
                featureKey = saved.FeatureKey,
                isEnabled = saved.IsEnabled,
                updatedAt = saved.UpdatedAt,
            });
        });

        group.MapDelete("/features/{featureKey}", async (
            long guildId,
            string featureKey,
            FeatureFlagService featureFlagService,
            CancellationToken cancellationToken) =>
        {
            if (guildId <= 0 || string.IsNullOrWhiteSpace(featureKey))
            {
                return Results.BadRequest(new { error = "Valid guild ID and feature key are required." });
            }

            bool cleared = await featureFlagService.ClearOverrideAsync(featureKey, (ulong)guildId, cancellationToken);
            return cleared ? Results.NoContent() : Results.NotFound();
        });

        return group;
    }
}
