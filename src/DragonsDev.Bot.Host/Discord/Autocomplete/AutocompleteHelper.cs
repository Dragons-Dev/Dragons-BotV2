using DisCatSharp.Entities;

namespace DragonsDev.Bot.Host.Discord.Autocomplete;

public sealed record AutocompleteItem(string Label, string Value, string? SearchText = null);

public static class AutocompleteHelper
{
    public const int MaxChoices = 25;
    public const int MaxChoiceLength = 100;

    public static IReadOnlyList<DiscordApplicationCommandAutocompleteChoice> Filter(
        IEnumerable<AutocompleteItem> items,
        string? query)
    {
        string normalizedQuery = (query ?? string.Empty).Trim();

        IEnumerable<AutocompleteItem> ordered = string.IsNullOrEmpty(normalizedQuery)
            ? items.OrderBy(i => i.Label, StringComparer.OrdinalIgnoreCase)
            : items
                .Select(item => (Item: item, Rank: GetMatchRank(item, normalizedQuery)))
                .Where(x => x.Rank < int.MaxValue)
                .OrderBy(x => x.Rank)
                .ThenBy(x => x.Item.Label, StringComparer.OrdinalIgnoreCase)
                .Select(x => x.Item);

        return ordered
            .Take(MaxChoices)
            .Select(i => new DiscordApplicationCommandAutocompleteChoice(
                Truncate(i.Label, MaxChoiceLength),
                Truncate(i.Value, MaxChoiceLength)))
            .ToList();
    }

    private static int GetMatchRank(AutocompleteItem item, string query)
    {
        if (item.Label.StartsWith(query, StringComparison.OrdinalIgnoreCase)
            || item.Value.StartsWith(query, StringComparison.OrdinalIgnoreCase))
        {
            return 0;
        }

        if (item.Label.Contains(query, StringComparison.OrdinalIgnoreCase)
            || item.Value.Contains(query, StringComparison.OrdinalIgnoreCase))
        {
            return 1;
        }

        if (!string.IsNullOrEmpty(item.SearchText)
            && item.SearchText.Contains(query, StringComparison.OrdinalIgnoreCase))
        {
            return 2;
        }

        return int.MaxValue;
    }

    private static string Truncate(string value, int maxLength)
        => value.Length <= maxLength ? value : value[..maxLength];
}
