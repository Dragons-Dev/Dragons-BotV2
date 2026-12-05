# syntax=docker/dockerfile:1

FROM mcr.microsoft.com/dotnet/sdk:10.0-alpine AS build
WORKDIR /src

COPY Directory.Build.props DragonsDev.Bot.slnx ./
COPY src/DragonsDev.Bot.Core/DragonsDev.Bot.Core.csproj src/DragonsDev.Bot.Core/
COPY src/DragonsDev.Bot.Infrastructure/DragonsDev.Bot.Infrastructure.csproj src/DragonsDev.Bot.Infrastructure/
COPY src/DragonsDev.Bot.Host/DragonsDev.Bot.Host.csproj src/DragonsDev.Bot.Host/
RUN dotnet restore src/DragonsDev.Bot.Host/DragonsDev.Bot.Host.csproj

COPY assets/ assets/
COPY src/ src/
RUN dotnet publish src/DragonsDev.Bot.Host/DragonsDev.Bot.Host.csproj \
    --configuration Release \
    --no-restore \
    --output /app/publish

FROM mcr.microsoft.com/dotnet/aspnet:10.0-alpine AS runtime
WORKDIR /app

ENV ASPNETCORE_URLS=http://+:8080
EXPOSE 8080

COPY --from=build /app/publish ./

USER $APP_UID
ENTRYPOINT ["dotnet", "DragonsDev.Bot.Host.dll"]
