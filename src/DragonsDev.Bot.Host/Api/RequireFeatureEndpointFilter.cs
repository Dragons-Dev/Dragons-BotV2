using DragonsDev.Bot.Core.Services;

namespace DragonsDev.Bot.Host.Api;

public sealed class RequireFeatureEndpointFilter(string featureKey) : IEndpointFilter
{
    public async ValueTask<object?> InvokeAsync(EndpointFilterInvocationContext context, EndpointFilterDelegate next)
    {
        FeatureFlagService featureFlags = context.HttpContext.RequestServices.GetRequiredService<FeatureFlagService>();

        ulong? guildId = null;
        if (context.HttpContext.Request.RouteValues.TryGetValue("guildId", out object? rawGuildId)
            && ulong.TryParse(rawGuildId?.ToString(), out ulong parsed)
            && parsed > 0)
        {
            guildId = parsed;
        }

        bool enabled = await featureFlags.IsEnabledAsync(featureKey, guildId, context.HttpContext.RequestAborted);
        if (!enabled)
        {
            return Results.Problem(
                title: "Feature Disabled",
                detail: $"The '{featureKey}' feature is currently disabled.",
                statusCode: StatusCodes.Status403Forbidden);
        }

        return await next(context);
    }
}

public static class FeatureEndpointFilterExtensions
{
    public static RouteGroupBuilder RequireFeature(this RouteGroupBuilder group, string featureKey)
    {
        group.AddEndpointFilter(new RequireFeatureEndpointFilter(featureKey));
        return group;
    }
}
