using DragonsDev.Bot.Core.Abstractions;
using DragonsDev.Bot.Host.Discord;
using DragonsDev.Bot.Host.Modules;
using DragonsDev.Bot.Host.Options;
using DragonsDev.Bot.Infrastructure;
using DragonsDev.Bot.Infrastructure.Data;
using DragonsDev.Bot.Infrastructure.Options;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Options;

WebApplicationBuilder builder = WebApplication.CreateBuilder(args);

builder.Services.Configure<DiscordOptions>(builder.Configuration.GetSection(DiscordOptions.SectionName));
builder.Services.AddInfrastructure(builder.Configuration);

builder.Services.AddSingleton<ApplicationEmojiCache>();
builder.Services.AddSingleton<IApplicationEmojiProvider>(sp => sp.GetRequiredService<ApplicationEmojiCache>());
builder.Services.AddSingleton<SlashCommandErrorHandler>();

builder.Services.AddBotModules(builder.Configuration);

builder.Services.AddSingleton<DiscordBotHostedService>();
builder.Services.AddSingleton<IBotStatusProvider>(sp => sp.GetRequiredService<DiscordBotHostedService>());
builder.Services.AddHostedService(sp => sp.GetRequiredService<DiscordBotHostedService>());

WebApplication app = builder.Build();

DatabaseOptions dbOptions = app.Services.GetRequiredService<IOptions<DatabaseOptions>>().Value;
if (dbOptions.AutoEnsureCreated)
{
    IDbContextFactory<AppDbContext> dbFactory = app.Services.GetRequiredService<IDbContextFactory<AppDbContext>>();
    await using AppDbContext db = await dbFactory.CreateDbContextAsync();
    await db.Database.EnsureCreatedAsync();
}

app.Services.GetRequiredService<BotModuleRegistry>().MapEndpoints(app);

await app.RunAsync();

public partial class Program;
