using DisCatSharp.ApplicationCommands.Attributes;
using DisCatSharp.ApplicationCommands.Context;
using DisCatSharp.Entities;
using DragonsDev.Bot.Core.Metadata;

namespace DragonsDev.Bot.Host.Discord.Autocomplete;

public sealed class SettingKeyAutocompleteProvider : IAutocompleteProvider
{
    public Task<IEnumerable<DiscordApplicationCommandAutocompleteChoice>> Provider(AutocompleteContext context)
    {
        string? query = context.FocusedOption?.Value?.ToString();

        IEnumerable<AutocompleteItem> items = SettingMetadata.All.Select(d => new AutocompleteItem(
            Label: d.DisplayName,
            Value: d.Key.ToString(),
            SearchText: $"{d.Key} {d.Description}"));

        IEnumerable<DiscordApplicationCommandAutocompleteChoice> choices = AutocompleteHelper.Filter(items, query);
        return Task.FromResult(choices);
    }
}
