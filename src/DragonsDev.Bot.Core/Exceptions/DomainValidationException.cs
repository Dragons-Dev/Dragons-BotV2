namespace DragonsDev.Bot.Core.Exceptions;

/// <summary>
/// Represents a domain validation error whose message is safe to display to end users.
/// </summary>
public sealed class DomainValidationException(string message) : Exception(message);
