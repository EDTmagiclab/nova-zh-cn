using System;
using System.Globalization;
using Avalonia;
using Avalonia.Data.Converters;

namespace Gx80Installer.Converters;

/// <summary>A bound null must mean "keep the theme's value", not "no value" (which would make text invisible).</summary>
public sealed class NullToUnset : IValueConverter
{
    public object? Convert(object? value, Type targetType, object? parameter, CultureInfo culture) => value ?? AvaloniaProperty.UnsetValue;
    public object? ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture) => throw new NotSupportedException();
}

public sealed class NotConverter : IValueConverter
{
    public object? Convert(object? value, Type targetType, object? parameter, CultureInfo culture) => value is bool b ? !b : AvaloniaProperty.UnsetValue;
    public object? ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture) => throw new NotSupportedException();
}
