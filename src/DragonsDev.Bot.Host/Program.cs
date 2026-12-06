using DragonsDev.Bot.Core.Abstractions;
using DragonsDev.Bot.Core.Exceptions;
using DragonsDev.Bot.Host.Discord;
using DragonsDev.Bot.Host.Modules;
using DragonsDev.Bot.Host.Options;
using DragonsDev.Bot.Infrastructure;
using DragonsDev.Bot.Infrastructure.Data;
using DragonsDev.Bot.Infrastructure.Options;
using Microsoft.AspNetCore.Diagnostics;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Options;

WebApplicationBuilder builder = WebApplication.CreateBuilder(args);

builder.Services.Configure<DiscordOptions>(builder.Configuration.GetSection(DiscordOptions.SectionName));
builder.Services.AddInfrastructure(builder.Configuration);
builder.Services.AddProblemDetails();

builder.Services.AddSingleton<ApplicationEmojiCache>();
builder.Services.AddSingleton<IApplicationEmojiProvider>(sp => sp.GetRequiredService<ApplicationEmojiCache>());
builder.Services.AddSingleton<SlashCommandErrorHandler>();

builder.Services.AddBotModules(builder.Configuration);

builder.Services.AddSingleton<DiscordBotHostedService>();
builder.Services.AddSingleton<IBotStatusProvider>(sp => sp.GetRequiredService<DiscordBotHostedService>());
builder.Services.AddSingleton<IDiscordClientAccessor>(sp => sp.GetRequiredService<DiscordBotHostedService>());
builder.Services.AddHostedService(sp => sp.GetRequiredService<DiscordBotHostedService>());

WebApplication app = builder.Build();

app.UseExceptionHandler(exceptionApp =>
{
    exceptionApp.Run(async context =>
    {
        Exception? exception = context.Features.Get<IExceptionHandlerFeature>()?.Error;
        if (exception is DomainValidationException validationEx)
        {
            await Results.Problem(
                    title: "Validation Failed",
                    detail: validationEx.Message,
                    statusCode: StatusCodes.Status400BadRequest)
                .ExecuteAsync(context);
            return;
        }

        await Results.Problem(
                title: "Internal Server Error",
                statusCode: StatusCodes.Status500InternalServerError)
            .ExecuteAsync(context);
    });
});

DatabaseOptions dbOptions = app.Services.GetRequiredService<IOptions<DatabaseOptions>>().Value;
if (dbOptions.AutoEnsureCreated)
{
    IDbContextFactory<AppDbContext> dbFactory = app.Services.GetRequiredService<IDbContextFactory<AppDbContext>>();
    await using AppDbContext db = await dbFactory.CreateDbContextAsync();
    if (db.Database.GetMigrations().Any())
    {
        await db.Database.MigrateAsync();
    }
    else
    {
        await db.Database.EnsureCreatedAsync();
    }
}

app.Services.GetRequiredService<BotModuleRegistry>().MapEndpoints(app);

await app.RunAsync();

public partial class Program;
