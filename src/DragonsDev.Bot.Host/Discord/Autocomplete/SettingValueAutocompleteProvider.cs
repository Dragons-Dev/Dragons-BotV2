using DisCatSharp;
using DisCatSharp.ApplicationCommands.Attributes;
using DisCatSharp.ApplicationCommands.Context;
using DisCatSharp.Entities;
using DisCatSharp.Enums;
using DragonsDev.Bot.Core.Enums;
using DragonsDev.Bot.Core.Metadata;
using DragonsDev.Bot.Host.Discord.UI;

namespace DragonsDev.Bot.Host.Discord.Autocomplete;

public sealed class SettingValueAutocompleteProvider : IAutocompleteProvider
{
    public const string RemoveSentinel = "__remove__";
    public const string RemoveLabel = "❌ Remove Setting ❌";

    public Task<IEnumerable<DiscordApplicationCommandAutocompleteChoice>> Provider(AutocompleteContext context)
    {
        // Guard against unprivileged users enumerating private guild channels/roles via autocomplete.
        if (context.Guild is null
            || context.Member is null
            || !context.Member.Permissions.HasPermission(Permissions.ManageGuild))
        {
            return Task.FromResult(Enumerable.Empty<DiscordApplicationCommandAutocompleteChoice>());
        }

        string? rawKey = context.Options
            .FirstOrDefault(o => o.Name.Equals("key", StringComparison.OrdinalIgnoreCase))
            ?.Value?.ToString();

        if (!SettingMetadata.TryParse(rawKey, out SettingKey settingKey))
        {
            IEnumerable<DiscordApplicationCommandAutocompleteChoice> hint =
            [
                new DiscordApplicationCommandAutocompleteChoice("Please select a setting first", string.Empty),
            ];
            return Task.FromResult(hint);
        }

        string query = (context.FocusedOption?.Value?.ToString() ?? string.Empty).Trim();
        SettingDefinition definition = SettingMetadata.Get(settingKey);

        List<AutocompleteItem> items = definition.ValueKind switch
        {
            SettingValueKind.Role => BuildRoleItems(context.Guild),
            SettingValueKind.Text => BuildTextItems(query),
            _ => BuildChannelItems(context.Guild, definition.ValueKind),
        };

        List<DiscordApplicationCommandAutocompleteChoice> choices = [];
        if (string.IsNullOrEmpty(query) || RemoveLabel.Contains(query, StringComparison.OrdinalIgnoreCase))
        {
            choices.Add(new DiscordApplicationCommandAutocompleteChoice(RemoveLabel, RemoveSentinel));
        }

        int remainingSlots = AutocompleteHelper.MaxChoices - choices.Count;
        choices.AddRange(AutocompleteHelper.Filter(items, query).Take(remainingSlots));

        return Task.FromResult<IEnumerable<DiscordApplicationCommandAutocompleteChoice>>(choices);
    }

    private static List<AutocompleteItem> BuildRoleItems(DiscordGuild guild)
        => guild.Roles.Values
            .Where(r => r.Id != guild.Id)
            .OrderByDescending(r => r.Position)
            .Select(r => new AutocompleteItem(
                Label: $"@{r.Name}",
                Value: r.Id.ToString(),
                SearchText: r.Name))
            .ToList();

    private static List<AutocompleteItem> BuildChannelItems(DiscordGuild guild, SettingValueKind kind)
        => guild.Channels.Values
            .Where(c => DiscordSettingFormatter.MatchesChannelKind(c, kind))
            .OrderBy(c => c.Position)
            .Select(c => new AutocompleteItem(
                Label: FormatChannelLabel(c),
                Value: c.Id.ToString(),
                SearchText: c.Name))
            .ToList();

    private static List<AutocompleteItem> BuildTextItems(string query)
    {
        List<AutocompleteItem> items =
        [
            new("Dragon Scales", "Dragon Scales"),
        ];

        if (!string.IsNullOrWhiteSpace(query)
            && !items.Any(i => i.Value.Equals(query, StringComparison.OrdinalIgnoreCase)))
        {
            items.Insert(0, new AutocompleteItem(query, query));
        }

        return items;
    }

    private static string FormatChannelLabel(DiscordChannel channel)
        => channel.Type switch
        {
            ChannelType.Voice or ChannelType.Stage => $"🔊 {channel.Name}",
            ChannelType.Category => $"📁 {channel.Name}",
            _ => $"#{channel.Name}",
        };
}
