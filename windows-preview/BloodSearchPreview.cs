using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

public sealed class PreviewRow
{
    public string Title { get; set; }
    public string Detail { get; set; }
}

public static class BloodSearchWindowsPreview
{
    private static Window window;
    private static TextBox query;
    private static ListBox results;
    private static TextBlock meta;
    private static bool commandsMode;
    private static string capture;

    private static readonly PreviewRow[] files = {
        Row("Meeting notes.txt", @"C:\Users\Demo\Documents\Work"),
        Row("Project notes.txt", @"C:\Users\Demo\Documents\Projects"),
        Row("Reading notes.txt", @"C:\Users\Demo\Documents\Personal"),
        Row("Release notes.txt", @"C:\Users\Demo\Documents\Blood Search"),
        Row("Research notes.txt", @"C:\Users\Demo\Documents\Research"),
        Row("Invoice December.txt", @"C:\Users\Demo\Documents\Invoices")
    };
    private static readonly PreviewRow[] commands = {
        Row("/name", "Search filenames only"),
        Row("/path", "Search anywhere in a full path"),
        Row("/refresh", "Refresh the filename index"),
        Row("/folders", "Choose which folders to index"),
        Row("/auto", "Configure scheduled refresh"),
        Row("/help", "Show all commands")
    };

    private static PreviewRow Row(string title, string detail)
    {
        return new PreviewRow { Title = title, Detail = detail };
    }

    [STAThread]
    public static int Main(string[] args)
    {
        try
        {
            string mode = "search";
            bool dark = false;
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--capture" && i + 1 < args.Length) capture = args[++i];
                else if (args[i] == "--commands") mode = "commands";
                else if (args[i] == "--dark") dark = true;
                else throw new ArgumentException("Unknown or incomplete argument: " + args[i]);
            }
            var app = new Application();
            window = (Window)XamlReader.Parse(Xaml);
            query = (TextBox)window.FindName("Query");
            results = (ListBox)window.FindName("Results");
            meta = (TextBlock)window.FindName("Meta");
            if (dark)
            {
                Brush("Surface", "#202020");
                Brush("InputSurface", "#171717");
                Brush("Ink", "#EDEDED");
                Brush("Muted", "#B3B3B3");
                Brush("Line", "#444444");
                Brush("Selected", "#263449");
                Brush("Accent", "#47A8FF");
            }
            query.TextChanged += delegate { Search(); };
            results.MouseDoubleClick += delegate { RunSelected(); };
            window.PreviewKeyDown += OnKey;
            ((Button)window.FindName("Commands")).Click += delegate { SetQuery("/"); };
            ((Button)window.FindName("Settings")).Click += delegate {
                meta.Text = "UI preview: Windows search settings have not been connected yet.";
            };
            ((Button)window.FindName("Close")).Click += delegate { window.Close(); };
            ((FrameworkElement)window.FindName("Header")).MouseLeftButtonDown += delegate(object sender, MouseButtonEventArgs e) {
                if (e.OriginalSource is TextBlock) window.DragMove();
            };
            query.Text = mode == "commands" ? "/" : "notes";
            Search();
            if (capture != null)
            {
                window.WindowStartupLocation = WindowStartupLocation.Manual;
                window.Left = -10000;
                window.Top = -10000;
                window.ShowActivated = false;
                window.ShowInTaskbar = false;
                window.Loaded += delegate {
                    window.Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle, new Action(Capture));
                };
            }
            else
            {
                window.Loaded += delegate { query.Focus(); };
            }
            app.Run(window);
            return Environment.ExitCode;
        }
        catch (Exception error)
        {
            if (capture != null) File.WriteAllText(capture + ".error.txt", error.ToString());
            else MessageBox.Show(error.Message, "Blood Search preview");
            return 1;
        }
    }

    private static void Brush(string key, string color)
    {
        window.Resources[key] = new SolidColorBrush((Color)ColorConverter.ConvertFromString(color));
    }

    private static void SetQuery(string text)
    {
        query.Text = text;
        query.CaretIndex = text.Length;
        query.Focus();
    }

    private static void Search()
    {
        string text = query.Text;
        bool nameOnly = text.StartsWith("/name ", StringComparison.Ordinal);
        bool pathMode = text.StartsWith("/path ", StringComparison.Ordinal);
        commandsMode = text.StartsWith("/", StringComparison.Ordinal) && !nameOnly && !pathMode;
        IEnumerable<PreviewRow> matches;
        if (commandsMode)
        {
            matches = commands.Where(row => row.Title.StartsWith(text, StringComparison.OrdinalIgnoreCase));
        }
        else
        {
            string term = nameOnly || pathMode ? text.Substring(6) : text;
            matches = term.Length == 0 ? new PreviewRow[0] :
                files.Where(row => (nameOnly ? row.Title : row.Detail + "\\" + row.Title)
                    .IndexOf(term, StringComparison.OrdinalIgnoreCase) >= 0);
        }
        var rows = matches.ToList();
        results.ItemsSource = rows;
        results.SelectedIndex = rows.Count > 0 ? 0 : -1;
        results.Visibility = rows.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
        meta.Text = commandsMode ? "Commands · " + rows.Count + " available" :
            rows.Count + " example matches";
        ((TextBlock)window.FindName("Keys")).Text = commandsMode ?
            "↑ ↓  Select     Tab  Complete     Enter  Run     Esc  Close" :
            "↑ ↓  Select     Enter  Open     Ctrl+L  Search     Esc  Close";
    }

    private static void RunSelected()
    {
        var selected = results.SelectedItem as PreviewRow;
        if (selected == null) return;
        if (!commandsMode)
        {
            meta.Text = "Sample file only: " + selected.Title;
            return;
        }
        if (selected.Title == "/name" || selected.Title == "/path") SetQuery(selected.Title + " ");
        else if (selected.Title == "/help") SetQuery("/");
        else meta.Text = "UI preview: " + selected.Title + " is not connected to the search engine.";
    }

    private static void OnKey(object sender, KeyEventArgs e)
    {
        if (e.Key == Key.Escape) { window.Close(); e.Handled = true; }
        else if (e.Key == Key.L && Keyboard.Modifiers == ModifierKeys.Control)
        {
            query.Focus(); query.SelectAll(); e.Handled = true;
        }
        else if (e.Key == Key.Down || e.Key == Key.Up)
        {
            if (results.Items.Count > 0)
            {
                results.SelectedIndex = Math.Max(0, Math.Min(results.Items.Count - 1,
                    results.SelectedIndex + (e.Key == Key.Down ? 1 : -1)));
                results.ScrollIntoView(results.SelectedItem);
            }
            e.Handled = true;
        }
        else if (e.Key == Key.Enter) { RunSelected(); e.Handled = true; }
        else if (e.Key == Key.Tab && commandsMode && results.SelectedItem != null)
        {
            var row = (PreviewRow)results.SelectedItem;
            SetQuery(row.Title == "/name" || row.Title == "/path" ? row.Title + " " : row.Title);
            e.Handled = true;
        }
    }

    private static void Capture()
    {
        try
        {
            var content = (FrameworkElement)window.Content;
            content.UpdateLayout();
            int width = (int)Math.Ceiling(content.ActualWidth);
            int height = (int)Math.Ceiling(content.ActualHeight);
            var image = new RenderTargetBitmap(width, height, 96, 96, PixelFormats.Pbgra32);
            image.Render(content);
            var encoder = new PngBitmapEncoder();
            encoder.Frames.Add(BitmapFrame.Create(image));
            Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(capture)));
            using (var output = File.Create(capture)) encoder.Save(output);
        }
        catch (Exception error)
        {
            File.WriteAllText(capture + ".error.txt", error.ToString());
            Environment.ExitCode = 1;
        }
        finally { window.Close(); }
    }

    private const string Xaml = @"
<Window xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation'
        xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml'
        Title='Blood Search Windows UI preview' Width='740' SizeToContent='Height'
        WindowStartupLocation='CenterScreen' WindowStyle='None' ResizeMode='NoResize'
        Background='Transparent' AllowsTransparency='True' FontFamily='Segoe UI'
        FontSize='14' UseLayoutRounding='True'>
 <Window.Resources>
  <SolidColorBrush x:Key='Surface' Color='#FAFAFA'/>
  <SolidColorBrush x:Key='InputSurface' Color='#FFFFFF'/>
  <SolidColorBrush x:Key='Ink' Color='#171717'/>
  <SolidColorBrush x:Key='Muted' Color='#4D4D4D'/>
  <SolidColorBrush x:Key='Line' Color='#D8D8D8'/>
  <SolidColorBrush x:Key='Selected' Color='#EDF4FF'/>
  <SolidColorBrush x:Key='Accent' Color='#006BFF'/>
  <Style TargetType='TextBlock'><Setter Property='Foreground' Value='{DynamicResource Ink}'/></Style>
  <Style TargetType='Button'>
   <Setter Property='Foreground' Value='{DynamicResource Ink}'/>
   <Setter Property='Background' Value='{DynamicResource Surface}'/>
   <Setter Property='Padding' Value='12,7'/><Setter Property='Margin' Value='8,0,0,0'/>
   <Setter Property='Template'><Setter.Value><ControlTemplate TargetType='Button'>
    <Border Background='{TemplateBinding Background}' BorderBrush='{DynamicResource Line}' BorderThickness='1' CornerRadius='6' Padding='{TemplateBinding Padding}'>
     <ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/>
    </Border>
   </ControlTemplate></Setter.Value></Setter>
  </Style>
  <Style TargetType='ListBoxItem'>
   <Setter Property='HorizontalContentAlignment' Value='Stretch'/>
   <Setter Property='Padding' Value='12,6'/><Setter Property='Margin' Value='0,2'/>
   <Setter Property='Template'><Setter.Value><ControlTemplate TargetType='ListBoxItem'>
    <Border x:Name='Row' CornerRadius='6' Background='Transparent' Padding='{TemplateBinding Padding}'>
     <ContentPresenter/>
    </Border>
    <ControlTemplate.Triggers>
     <Trigger Property='IsSelected' Value='True'><Setter TargetName='Row' Property='Background' Value='{DynamicResource Selected}'/></Trigger>
    </ControlTemplate.Triggers>
   </ControlTemplate></Setter.Value></Setter>
  </Style>
 </Window.Resources>
 <Border Background='{DynamicResource Surface}' BorderBrush='{DynamicResource Line}' BorderThickness='1' CornerRadius='8' Padding='20'>
  <StackPanel>
   <DockPanel x:Name='Header' Margin='0,0,0,16'>
    <StackPanel Orientation='Horizontal' DockPanel.Dock='Right'>
     <Button x:Name='Commands' Content='Commands /'/>
     <Button x:Name='Settings' Content='Settings'/>
     <Button x:Name='Close' Content='Esc'/>
    </StackPanel>
    <TextBlock Text='Blood Search' FontWeight='SemiBold' VerticalAlignment='Center' Foreground='{DynamicResource Ink}'/>
   </DockPanel>
   <Border Background='{DynamicResource InputSurface}' BorderBrush='{DynamicResource Accent}' BorderThickness='1,1,1,2' CornerRadius='6' Padding='14,12'>
    <DockPanel>
     <TextBlock FontFamily='Segoe MDL2 Assets' Text='&#xE721;' FontSize='20' Margin='0,0,12,0' VerticalAlignment='Center' Foreground='{DynamicResource Muted}'/>
     <TextBox x:Name='Query' FontSize='24' BorderThickness='0' Background='Transparent' Foreground='{DynamicResource Ink}' CaretBrush='{DynamicResource Ink}' Padding='0' VerticalContentAlignment='Center'/>
    </DockPanel>
   </Border>
   <TextBlock x:Name='Meta' FontSize='13' Foreground='{DynamicResource Muted}' Margin='0,14,0,10' TextWrapping='Wrap'/>
   <ListBox x:Name='Results' Background='Transparent' BorderThickness='0' MaxHeight='360'
            ScrollViewer.HorizontalScrollBarVisibility='Disabled' ScrollViewer.VerticalScrollBarVisibility='Auto'>
    <ListBox.ItemTemplate><DataTemplate>
     <StackPanel>
      <TextBlock Text='{Binding Title}' FontWeight='SemiBold' Foreground='{DynamicResource Ink}'/>
      <TextBlock Text='{Binding Detail}' Foreground='{DynamicResource Muted}' FontSize='13' Margin='0,4,0,0' TextTrimming='CharacterEllipsis'/>
     </StackPanel>
    </DataTemplate></ListBox.ItemTemplate>
   </ListBox>
   <TextBlock x:Name='Keys' FontSize='13' Foreground='{DynamicResource Muted}' Margin='0,14,0,0'/>
   <TextBlock Text='Windows UI prototype · Sample data' FontSize='13' Foreground='{DynamicResource Muted}' Margin='0,12,0,0'/>
  </StackPanel>
 </Border>
</Window>";
}
