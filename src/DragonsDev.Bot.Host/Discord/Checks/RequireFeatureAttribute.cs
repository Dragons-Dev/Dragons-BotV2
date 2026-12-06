using DisCatSharp.ApplicationCommands.Attributes;
using DisCatSharp.ApplicationCommands.Context;
using DragonsDev.Bot.Core.Services;

namespace DragonsDev.Bot.Host.Discord.Checks;

/// <summary>
/// Restricts an application command or group to guilds where the specified feature flag is enabled.
/// </summary>
[AttributeUsage(AttributeTargets.Class | AttributeTargets.Method, AllowMultiple = true)]
public sealed class RequireFeatureAttribute(string featureKey) : ApplicationCommandCheckBaseAttribute
{
    public string FeatureKey { get; } = featureKey;

    public override async Task<bool> ExecuteChecksAsync(BaseContext ctx)
    {
        FeatureFlagService? service = ctx.Services.GetService<FeatureFlagService>();
        if (service is null)
        {
            return true;
        }

        return await service.IsEnabledAsync(FeatureKey, ctx.Guild?.Id);
    }
}
