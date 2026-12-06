using DisCatSharp;
using DisCatSharp.ApplicationCommands.Attributes;
using DisCatSharp.ApplicationCommands.Context;
using DisCatSharp.Entities;
using DisCatSharp.Enums;
using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Core.Metadata;
using DragonsDev.Bot.Core.Services;
using DragonsDev.Bot.Host.Modules;

namespace DragonsDev.Bot.Host.Discord.Autocomplete;

public sealed class FeatureKeyAutocompleteProvider : IAutocompleteProvider
{
    public async Task<IEnumerable<DiscordApplicationCommandAutocompleteChoice>> Provider(AutocompleteContext context)
    {
        if (context.Guild is null
            || context.Member is null
            || !context.Member.Permissions.HasPermission(Permissions.ManageGuild))
        {
            return [];
        }

        string? query = context.FocusedOption?.Value?.ToString();

        Dictionary<string, AutocompleteItem> items = new(StringComparer.OrdinalIgnoreCase);

        BotModuleRegistry? moduleRegistry = context.Services.GetService<BotModuleRegistry>();
        if (moduleRegistry is not null)
        {
            foreach (IBotModule module in moduleRegistry.Modules)
            {
                items[module.FeatureKey] = new AutocompleteItem(
                    Label: $"{module.DisplayName} ({module.FeatureKey})",
                    Value: module.FeatureKey,
                    SearchText: module.Description);
            }
        }

        foreach (FeatureDefinition definition in FeatureMetadata.All)
        {
            items.TryAdd(
                definition.Key,
                new AutocompleteItem(
                    Label: $"{definition.DisplayName} ({definition.Key})",
                    Value: definition.Key,
                    SearchText: definition.Description));
        }

        FeatureFlagService? featureFlagService = context.Services.GetService<FeatureFlagService>();
        if (featureFlagService is not null)
        {
            IReadOnlyList<FeatureFlag> storedFlags = await featureFlagService.GetForGuildAsync(context.Guild.Id);
            foreach (FeatureFlag flag in storedFlags)
            {
                items.TryAdd(
                    flag.FeatureKey,
                    new AutocompleteItem(
                        Label: flag.FeatureKey,
                        Value: flag.FeatureKey));
            }
        }

        return AutocompleteHelper.Filter(items.Values, query);
    }
}
