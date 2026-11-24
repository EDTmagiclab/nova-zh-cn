// SPDX-License-Identifier: GPL-2.0-only
using System;
using System.Collections.Generic;
using System.Diagnostics;
using Avalonia.Controls;
using NovaWebcam.ViewModels;

namespace NovaWebcam;

public partial class MainWindow : Window
{
    private readonly MainViewModel _vm = new();

    public MainWindow()
    {
        InitializeComponent();
        DataContext = _vm;
        _vm.HelpReceived += (title, text, actions) => new HelpWindow(title, text, actions).ShowDialog(this);
        Closing += (_, _) => _vm.ShutDown();
        Opened += (_, _) =>
        {
            if (Environment.GetEnvironmentVariable("GX80_AUTOSTART") == "1") _vm.StartStopCommand.Execute(null);
        };
    }
}
