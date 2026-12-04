using DisCatSharp.ApplicationCommands.Attributes;
using DisCatSharp.ApplicationCommands.Context;
using DisCatSharp.Entities;
using DragonsDev.Core.Entities;
using DragonsDev.Core.Metadata;
using DragonsDev.Core.Services;

namespace DragonsDev.Bot.Discord.Autocomplete;

public sealed class FeatureKeyAutocompleteProvider : IAutocompleteProvider
{
    public async Task<IEnumerable<DiscordApplicationCommandAutocompleteChoice>> Provider(AutocompleteContext context)
    {
        string? query = context.FocusedOption?.Value?.ToString();

        Dictionary<string, AutocompleteItem> items = new(StringComparer.OrdinalIgnoreCase);
        foreach (FeatureDefinition definition in FeatureMetadata.All)
        {
            items[definition.Key] = new AutocompleteItem(
                Label: $"{definition.DisplayName} ({definition.Key})",
                Value: definition.Key,
                SearchText: definition.Description);
        }

        FeatureFlagService? featureFlagService = context.Services.GetService<FeatureFlagService>();
        if (featureFlagService is not null)
        {
            IReadOnlyList<FeatureFlag> storedFlags = await featureFlagService.GetAllAsync();
            foreach (FeatureFlag flag in storedFlags)
            {
                if (!items.ContainsKey(flag.FeatureKey))
                {
                    items[flag.FeatureKey] = new AutocompleteItem(
                        Label: flag.FeatureKey,
                        Value: flag.FeatureKey);
                }
            }
        }

        return AutocompleteHelper.Filter(items.Values, query);
    }
}
