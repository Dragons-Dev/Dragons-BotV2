using System.Reflection;
using DisCatSharp;
using DisCatSharp.ApplicationCommands;
using DisCatSharp.Entities;
using DisCatSharp.Enums;
using DisCatSharp.EventArgs;
using DragonsDev.Bot.Core.Abstractions;
using DragonsDev.Bot.Host.Modules;
using DragonsDev.Bot.Host.Options;
using Microsoft.Extensions.Options;

namespace DragonsDev.Bot.Host.Discord;

public sealed class DiscordBotHostedService(
    IOptions<DiscordOptions> options,
    IServiceProvider serviceProvider,
    ILoggerFactory loggerFactory,
    ApplicationEmojiCache emojiCache,
    SlashCommandErrorHandler errorHandler,
    BotModuleRegistry moduleRegistry,
    ILogger<DiscordBotHostedService> logger) : IHostedService, IBotStatusProvider, IDiscordClientAccessor, IAsyncDisposable
{
    private readonly DateTimeOffset _startedAt = DateTimeOffset.UtcNow;
    private readonly string _version = ResolveVersion();
    private DiscordClient? _client;
    private volatile bool _isConnected;
    private volatile bool _disconnected;

    public DiscordClient? Client => _client;

    public bool IsConnected => _isConnected && _client is not null;

    public BotStatusSnapshot GetSnapshot()
    {
        DiscordClient? client = _client;
        string username = client?.CurrentUser?.Username ?? "offline";
        int guildCount = client?.Guilds.Count ?? 0;
        int pingMs = client?.Ping ?? 0;

        return new BotStatusSnapshot(
            IsConnected: IsConnected,
            BotUsername: username,
            GuildCount: guildCount,
            GatewayPingMs: pingMs,
            StartedAt: _startedAt,
            Uptime: DateTimeOffset.UtcNow - _startedAt,
            Version: _version);
    }

    public async Task StartAsync(CancellationToken cancellationToken)
    {
        DiscordOptions discordOptions = options.Value;
        if (string.IsNullOrWhiteSpace(discordOptions.Token))
        {
            logger.LogWarning(
                "Discord:Token is not configured. Skipping Discord gateway connection; web API remains active.");
            return;
        }

        DiscordConfiguration config = new()
        {
            Token = discordOptions.Token,
            TokenType = TokenType.Bot,
            Intents = DiscordIntents.AllUnprivileged | moduleRegistry.GetRequiredIntents(),
            LoggerFactory = loggerFactory,
            ServiceProvider = serviceProvider,
            AutoReconnect = true,
            DisableUpdateCheck = true,
        };

        _client = new DiscordClient(config);

        ApplicationCommandsExtension appCommands = _client.UseApplicationCommands(new ApplicationCommandsConfiguration
        {
            ServiceProvider = serviceProvider,
        });

        appCommands.SlashCommandErrored += errorHandler.HandleAsync;

        Assembly commandAssembly = Assembly.GetExecutingAssembly();
        if (discordOptions.DebugGuildId is > 0)
        {
            appCommands.RegisterGuildCommands(commandAssembly, discordOptions.DebugGuildId.Value);
            logger.LogInformation(
                "Registered slash commands for debug guild {GuildId}.",
                discordOptions.DebugGuildId.Value);
        }
        else
        {
            appCommands.RegisterGlobalCommands(commandAssembly);
            logger.LogInformation("Registered global slash commands.");
        }

        _client.ClientErrored += OnClientErroredAsync;
        _client.Ready += OnReadyAsync;
        _client.Resumed += OnResumedAsync;
        _client.SocketClosed += OnSocketClosedAsync;
        _client.SocketErrored += OnSocketErroredAsync;

        moduleRegistry.ConfigureDiscord(_client, serviceProvider);

        await _client.ConnectAsync(
            new DiscordActivity("Dragons-Bot v4 (.NET 10)", ActivityType.Custom),
            UserStatus.Online);

        logger.LogInformation("Discord client connection initiated.");
    }

    public async Task StopAsync(CancellationToken cancellationToken)
    {
        _isConnected = false;
        if (_client is not null && !_disconnected)
        {
            _disconnected = true;
            logger.LogInformation("Disconnecting Discord client...");
            await _client.DisconnectAsync();
        }
    }

    public async ValueTask DisposeAsync()
    {
        DiscordClient? client = _client;
        _client = null;
        _isConnected = false;

        if (client is null)
        {
            return;
        }

        if (!_disconnected)
        {
            _disconnected = true;
            try
            {
                await client.DisconnectAsync();
            }
            catch (Exception ex)
            {
                logger.LogDebug(ex, "Ignoring disconnect error during DiscordClient disposal.");
            }
        }

        try
        {
            client.Dispose();
        }
        catch (InvalidOperationException ex)
        {
            logger.LogDebug(ex, "Ignoring incomplete-task disposal warning from DisCatSharp.");
        }
    }

    private static string ResolveVersion()
    {
        Assembly assembly = Assembly.GetExecutingAssembly();
        string? infoVersion = assembly
            .GetCustomAttribute<AssemblyInformationalVersionAttribute>()?
            .InformationalVersion;

        if (!string.IsNullOrWhiteSpace(infoVersion))
        {
            int plusIndex = infoVersion.IndexOf('+');
            return plusIndex > 0 ? infoVersion[..plusIndex] : infoVersion;
        }

        return assembly.GetName().Version?.ToString(3) ?? "4.0.0";
    }

    private Task OnReadyAsync(DiscordClient sender, ReadyEventArgs args)
    {
        _isConnected = true;
        logger.LogInformation(
            "Connected as {Username} ({UserId}) on {GuildCount} guild(s).",
            sender.CurrentUser.Username,
            sender.CurrentUser.Id,
            sender.Guilds.Count);

        string dragonScalePath = Path.Combine(
            AppContext.BaseDirectory,
            options.Value.EmojiAssetsPath,
            "dragon_scale.png");

        _ = Task.Run(() => emojiCache.EnsureEmojiAsync(sender, "dragon_scale", dragonScalePath));
        return Task.CompletedTask;
    }

    private Task OnResumedAsync(DiscordClient sender, ReadyEventArgs args)
    {
        _isConnected = true;
        logger.LogInformation("Discord gateway session resumed.");
        return Task.CompletedTask;
    }

    private Task OnSocketClosedAsync(DiscordClient sender, SocketCloseEventArgs args)
    {
        _isConnected = false;
        logger.LogWarning(
            "Discord gateway socket closed (Code: {CloseCode}, Message: {CloseMessage}).",
            args.CloseCode,
            args.CloseMessage);
        return Task.CompletedTask;
    }

    private Task OnSocketErroredAsync(DiscordClient sender, SocketErrorEventArgs args)
    {
        logger.LogError(args.Exception, "Discord gateway socket error.");
        return Task.CompletedTask;
    }

    private Task OnClientErroredAsync(DiscordClient sender, ClientErrorEventArgs args)
    {
        logger.LogError(args.Exception, "Discord client error in event '{EventName}'.", args.EventName);
        return Task.CompletedTask;
    }
}
