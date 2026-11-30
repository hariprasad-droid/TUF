using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Threading;

namespace TufIsland
{
    internal sealed class DashGpu
    {
        public string name { get; set; }
        public double util { get; set; }
        public double mem_used { get; set; }
        public double mem_total { get; set; }
        public double temp { get; set; }
    }

    internal sealed class DashSystem
    {
        public double cpu { get; set; }
        public double ram { get; set; }
        public double ram_total_gb { get; set; }
        public double disk_free_gb { get; set; }
        public double disk_total_gb { get; set; }
        public double? battery { get; set; }
        public bool plugged { get; set; }
        public double uptime_h { get; set; }
        public DashGpu gpu { get; set; }
    }

    internal sealed class DashBrain
    {
        public string provider { get; set; }
        public string provider_name { get; set; }
        public string model { get; set; }
        public bool ollama { get; set; }
        public List<string> local_models { get; set; }
        public string note { get; set; }
    }

    internal sealed class DashInfo
    {
        public DashSystem system { get; set; }
        public DashBrain brain { get; set; }
        public bool busy { get; set; }
        public string activity { get; set; }
    }

    internal sealed class HistoryItem
    {
        public string role { get; set; }
        public string content { get; set; }
    }

    internal sealed class ActionItem
    {
        public string at { get; set; }
        public string kind { get; set; }
        public string tool { get; set; }
        public string summary { get; set; }
    }

    internal sealed class HistoryInfo
    {
        public List<HistoryItem> messages { get; set; }
        public List<ActionItem> actions { get; set; }
    }

    internal sealed class ProviderItem
    {
        public string id { get; set; }
        public string name { get; set; }
        public string base_url { get; set; }
        public string signup { get; set; }
        public string key1 { get; set; }
        public string key2 { get; set; }
        public string model { get; set; }
        public bool custom { get; set; }
        public bool active { get; set; }
    }

    internal sealed class ProvidersInfo
    {
        public string active { get; set; }
        public string local_model { get; set; }
        public List<string> local_models { get; set; }
        public List<ProviderItem> providers { get; set; }
    }

    internal sealed class ActionResult
    {
        public bool ok { get; set; }
        public string message { get; set; }
        public List<string> models { get; set; }
    }

    internal sealed class SettingsInfo
    {
        public string approval { get; set; }
        public bool ask_before_screen { get; set; }
        public bool speak_replies { get; set; }
        public int max_steps { get; set; }
        public int keep_model_minutes { get; set; }
        public bool low_memory { get; set; }
        public bool think { get; set; }
        public int num_ctx { get; set; }
        public string model { get; set; }
        public string vision_model { get; set; }
    }

    // The dashboard window: System, History, API keys and Settings pages.
    internal sealed class Dashboard
    {
        internal readonly Window Window;
        readonly Island island;
        readonly DispatcherTimer timer = new DispatcherTimer();
        readonly Button[] navs;
        readonly UIElement[] panels;
        readonly Brush muted = new SolidColorBrush(Color.FromRgb(0x9A, 0x99, 0xA3));
        int page = -1;
        bool loadingSystem;

        [DllImport("dwmapi.dll")]
        static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribute, ref int value, int size);

        internal Dashboard(Island owner)
        {
            island = owner;
            using (Stream xaml = Assembly.GetExecutingAssembly().GetManifestResourceStream("Dashboard.xaml"))
                Window = (Window)XamlReader.Load(xaml);
            navs = new Button[] { Get<Button>("NavSystem"), Get<Button>("NavHistory"), Get<Button>("NavKeys"), Get<Button>("NavSettings") };
            panels = new UIElement[] { Get<UIElement>("PanelSystem"), Get<UIElement>("PanelHistory"), Get<UIElement>("PanelKeys"), Get<UIElement>("PanelSettings") };
            for (int i = 0; i < navs.Length; i++) {
                int index = i;
                navs[i].Click += async delegate { await ShowPage(index); };
            }
            Get<Button>("HistoryRefresh").Click += async delegate { await LoadHistory(); };
            Get<Button>("HistoryClear").Click += async delegate { await ClearHistory(); };
            Get<Button>("SetSave").Click += async delegate { await SaveSettings(); };
            Get<Button>("OpenData").Click += delegate { OpenFolder(DataFolder()); };
            Get<Button>("FreeMemory").Click += async delegate {
                SetText("FreeStatus", "Freeing memory…");
                SetText("FreeStatus", await island.FreeMemory());
                await LoadSystem();
            };
            timer.Interval = TimeSpan.FromSeconds(3);
            timer.Tick += async delegate { if (page == 0) await LoadSystem(); };
            Window.SourceInitialized += delegate {
                try {
                    int on = 1;  // dark title bar
                    DwmSetWindowAttribute(new WindowInteropHelper(Window).Handle, 20, ref on, 4);
                } catch (Exception) { }
            };
            Window.Closed += delegate { timer.Stop(); };
            Window.Loaded += async delegate { timer.Start(); await ShowPage(0); };
        }

        T Get<T>(string name) where T : class { return (T)Window.FindName(name); }

        Style Find(string key) { return (Style)Window.FindResource(key); }

        static string DataFolder()
        {
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "TUF");
        }

        static void OpenFolder(string path)
        {
            try { Process.Start("explorer.exe", "\"" + path + "\""); } catch (Exception) { }
        }

        internal async Task ShowPage(int index)
        {
            page = index;
            for (int i = 0; i < panels.Length; i++) {
                panels[i].Visibility = i == index ? Visibility.Visible : Visibility.Collapsed;
                navs[i].Tag = i == index ? "on" : null;
            }
            if (index == 0) await LoadSystem();
            else if (index == 1) await LoadHistory();
            else if (index == 2) await LoadKeys();
            else await LoadSettings();
        }

        void Online(bool ok)
        {
            Get<System.Windows.Shapes.Ellipse>("AgentLamp").Fill = ok ? Brushes.Aquamarine : Brushes.DarkGray;
            Get<TextBlock>("AgentState").Text = ok ? "Agent connected" : "Agent offline. Open TUF from the Start menu.";
        }

        async Task<T> Call<T>(string path, object body, int seconds) where T : class
        {
            try {
                T result = await island.Request<T>(path, body, seconds);
                Online(true);
                return result;
            } catch (Exception) {
                Online(false);
                return null;
            }
        }

        void SetText(string name, string text) { Get<TextBlock>(name).Text = text ?? ""; }

        void SetBar(string name, double value) { Get<ProgressBar>(name).Value = Math.Max(0, Math.Min(100, value)); }

        static string Pct(double value) { return value.ToString("0.#", CultureInfo.CurrentCulture) + "%"; }

        TextBlock Note(string text)
        {
            return new TextBlock { Text = text, Foreground = muted, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 0, 0, 8) };
        }

        // ----- System -----
        async Task LoadSystem()
        {
            if (loadingSystem) return;
            loadingSystem = true;
            try {
                DashInfo info = await Call<DashInfo>("dashboard", null, 10);
                if (info == null || info.system == null) return;
                DashSystem s = info.system;
                SetText("CpuValue", Pct(s.cpu));
                SetBar("CpuBar", s.cpu);
                SetText("RamValue", Pct(s.ram));
                SetText("RamDetail", "of " + s.ram_total_gb.ToString("0.#") + " GB");
                SetBar("RamBar", s.ram);
                SetText("DiskValue", s.disk_free_gb.ToString("0") + " GB free");
                SetText("DiskDetail", "of " + s.disk_total_gb.ToString("0") + " GB on the system drive");
                SetBar("DiskBar", s.disk_total_gb > 0 ? (s.disk_total_gb - s.disk_free_gb) * 100 / s.disk_total_gb : 0);
                SetText("BatteryValue", s.battery.HasValue ? Pct(s.battery.Value) : "—");
                SetText("BatteryDetail", s.battery.HasValue ? (s.plugged ? "Plugged in" : "On battery") : "No battery found");
                SetBar("BatteryBar", s.battery ?? 0);
                if (s.gpu != null) {
                    SetText("GpuValue", Pct(s.gpu.util));
                    SetText("GpuDetail", s.gpu.name + " · " + s.gpu.mem_used.ToString("0") + " / " + s.gpu.mem_total.ToString("0") + " MB · " + s.gpu.temp.ToString("0") + " °C");
                    SetBar("GpuBar", s.gpu.util);
                } else {
                    SetText("GpuValue", "—");
                    SetText("GpuDetail", "NVIDIA GPU is asleep or not found");
                    SetBar("GpuBar", 0);
                }
                SetText("UptimeValue", s.uptime_h < 48 ? s.uptime_h.ToString("0.#") + " h" : (s.uptime_h / 24).ToString("0.#") + " days");
                SetText("TaskState", info.busy ? "TUF is working: " + (info.activity ?? "") : "TUF is idle");
                DashBrain b = info.brain;
                if (b != null) {
                    SetText("BrainName", b.provider_name);
                    SetText("BrainModel", "Model: " + b.model);
                    SetText("BrainNote", b.note);
                    int count = b.local_models == null ? 0 : b.local_models.Count;
                    SetText("OllamaState", b.ollama ? "Ollama is running · " + count + " models on this PC" : "Ollama is not running");
                    SetText("LocalModels", count == 0 ? "" : String.Join("     ", b.local_models));
                }
            } finally {
                loadingSystem = false;
            }
        }

        // ----- History -----
        async Task LoadHistory()
        {
            HistoryInfo h = await Call<HistoryInfo>("history", null, 10);
            StackPanel chat = Get<StackPanel>("ChatList");
            StackPanel acts = Get<StackPanel>("ActionList");
            chat.Children.Clear();
            acts.Children.Clear();
            if (h == null) { chat.Children.Add(Note("The TUF agent is offline.")); return; }
            if (h.messages == null || h.messages.Count == 0)
                chat.Children.Add(Note("No conversation yet. Ask TUF something from the island."));
            else
                foreach (HistoryItem m in h.messages) chat.Children.Add(Bubble(m.role == "user", m.content));
            if (h.actions == null || h.actions.Count == 0)
                acts.Children.Add(Note("No actions yet."));
            else
                foreach (ActionItem a in h.actions) acts.Children.Add(ActionRow(a));
        }

        UIElement Bubble(bool mine, string text)
        {
            var box = new StackPanel();
            box.Children.Add(new TextBlock { Text = mine ? "You" : "TUF", FontSize = 11, Foreground = muted, Margin = new Thickness(0, 0, 0, 3) });
            box.Children.Add(new TextBlock { Text = text ?? "", TextWrapping = TextWrapping.Wrap, FontSize = 13.5 });
            return new Border {
                Child = box,
                CornerRadius = new CornerRadius(14),
                Padding = new Thickness(12, 8, 12, 9),
                Margin = mine ? new Thickness(60, 0, 0, 10) : new Thickness(0, 0, 60, 10),
                HorizontalAlignment = mine ? HorizontalAlignment.Right : HorizontalAlignment.Left,
                Background = new SolidColorBrush(mine ? Color.FromRgb(0x2A, 0x25, 0x3A) : Color.FromRgb(0x1C, 0x1C, 0x22))
            };
        }

        UIElement ActionRow(ActionItem a)
        {
            string label = "Done";
            Color color = Color.FromRgb(0x8E, 0xE4, 0xCA);
            if (a.kind == "approval_yes") label = "Allowed";
            else if (a.kind == "approval_no") { label = "Declined"; color = Color.FromRgb(0xF2, 0xA7, 0xA7); }
            else if (a.kind == "approval_cancel") { label = "Stopped"; color = Color.FromRgb(0xF3, 0xC9, 0x8B); }
            else if (a.kind == "tool_failed") { label = "Failed"; color = Color.FromRgb(0xF2, 0x8B, 0x8B); }
            else if (a.kind == "kill_switch") { label = "Stopped with Ctrl+Alt+Q"; color = Color.FromRgb(0xF3, 0xC9, 0x8B); }
            var row = new StackPanel { Margin = new Thickness(0, 0, 0, 10) };
            var top = new StackPanel { Orientation = Orientation.Horizontal };
            top.Children.Add(new TextBlock { Text = label, Foreground = new SolidColorBrush(color), FontWeight = FontWeights.SemiBold, FontSize = 12 });
            top.Children.Add(new TextBlock { Text = "  " + (a.at ?? ""), Foreground = muted, FontSize = 11.5 });
            row.Children.Add(top);
            string detail = String.IsNullOrEmpty(a.summary) ? (a.tool ?? "") : a.summary;
            if (detail.Length > 0) row.Children.Add(new TextBlock { Text = detail, TextWrapping = TextWrapping.Wrap, FontSize = 12.5 });
            return row;
        }

        async Task ClearHistory()
        {
            MessageBoxResult sure = MessageBox.Show(Window, "Clear the conversation history? Remembered notes stay.", "TUF", MessageBoxButton.YesNo, MessageBoxImage.Question);
            if (sure != MessageBoxResult.Yes) return;
            await Call<ActionResult>("forget", new { }, 8);
            await LoadHistory();
        }

        // ----- API keys -----
        async Task LoadKeys()
        {
            ProvidersInfo p = await Call<ProvidersInfo>("providers", null, 10);
            StackPanel list = Get<StackPanel>("ProviderList");
            list.Children.Clear();
            if (p == null || p.providers == null) { list.Children.Add(Note("The TUF agent is offline.")); return; }
            string activeName = null;
            foreach (ProviderItem item in p.providers) if (item.active) activeName = item.name;
            SetText("ActiveBrain", "TUF is using:  " + (activeName ?? ("This PC (Ollama) · " + p.local_model)));
            list.Children.Add(LocalCard(p));
            foreach (ProviderItem item in p.providers) list.Children.Add(ProviderCard(item));
        }

        Border Card(StackPanel root)
        {
            return new Border { Style = Find("Card"), Margin = new Thickness(0, 0, 0, 12), Child = root };
        }

        Button MakeButton(string text, string style)
        {
            return new Button { Content = text, Style = Find(style) };
        }

        DockPanel Header(string title, string subtitle, Button action)
        {
            var head = new DockPanel { Margin = new Thickness(0, 0, 0, 12) };
            if (action != null) {
                DockPanel.SetDock(action, Dock.Right);
                action.VerticalAlignment = VerticalAlignment.Top;
                action.Margin = new Thickness(0);
                head.Children.Add(action);
            }
            var text = new StackPanel();
            text.Children.Add(new TextBlock { Text = title, FontSize = 16, FontWeight = FontWeights.SemiBold });
            text.Children.Add(new TextBlock { Text = subtitle, FontSize = 11.5, Foreground = muted, TextWrapping = TextWrapping.Wrap });
            head.Children.Add(text);
            return head;
        }

        Grid Row(string label, UIElement input, UIElement after, UIElement last)
        {
            var grid = new Grid { Margin = new Thickness(0, 0, 0, 8) };
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(70) });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            var name = new TextBlock { Text = label, Foreground = muted, VerticalAlignment = VerticalAlignment.Center };
            grid.Children.Add(name);
            Grid.SetColumn(input, 1);
            grid.Children.Add(input);
            if (after != null) { Grid.SetColumn(after, 2); grid.Children.Add(after); }
            if (last != null) { Grid.SetColumn(last, 3); grid.Children.Add(last); }
            return grid;
        }

        TextBlock Saved(string masked)
        {
            return new TextBlock {
                Text = String.IsNullOrEmpty(masked) ? "empty" : "saved " + masked,
                Foreground = String.IsNullOrEmpty(masked) ? muted : new SolidColorBrush(Color.FromRgb(0x8E, 0xE4, 0xCA)),
                VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(12, 0, 10, 0), MinWidth = 90
            };
        }

        ListBox ModelPicker(TextBox target)
        {
            var picker = new ListBox { MaxHeight = 170, Visibility = Visibility.Collapsed, Margin = new Thickness(70, 0, 0, 8) };
            picker.SelectionChanged += delegate {
                if (picker.SelectedItem != null) target.Text = picker.SelectedItem.ToString();
            };
            return picker;
        }

        async Task FillModels(string id, ListBox picker, TextBlock status)
        {
            status.Text = "Loading models…";
            ActionResult r = await Call<ActionResult>("providers/models", new { id = id }, 45);
            if (r == null) { status.Text = "Agent offline."; return; }
            status.Text = r.message;
            picker.Items.Clear();
            if (r.models != null) foreach (string m in r.models) picker.Items.Add(m);
            picker.Visibility = picker.Items.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
        }

        async Task UseService(string id)
        {
            ActionResult r = await Call<ActionResult>("providers/use", new { id = id }, 10);
            await LoadKeys();
            SetText("KeysStatus", r == null ? "Agent offline." : r.message);
        }

        UIElement LocalCard(ProvidersInfo p)
        {
            bool inUse = true;
            foreach (ProviderItem item in p.providers) if (item.active) inUse = false;
            Button use = MakeButton(inUse ? "In use" : "Use", inUse ? "Ghost" : "Pill");
            use.IsEnabled = !inUse;
            var root = new StackPanel();
            root.Children.Add(Header("This PC (Ollama)", "Private and free. Nothing leaves your PC.", use));
            var model = new TextBox { Text = p.local_model ?? "" };
            Button list = MakeButton("List models", "Ghost");
            root.Children.Add(Row("Model", model, null, list));
            ListBox picker = ModelPicker(model);
            root.Children.Add(picker);
            var status = new TextBlock { Foreground = muted, VerticalAlignment = VerticalAlignment.Center, TextWrapping = TextWrapping.Wrap };
            var actions = new StackPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(70, 4, 0, 0) };
            Button save = MakeButton("Save model", "Pill");
            actions.Children.Add(save);
            actions.Children.Add(status);
            root.Children.Add(actions);
            list.Margin = new Thickness(8, 0, 0, 0);
            list.Click += async delegate { await FillModels("ollama", picker, status); };
            use.Click += async delegate { await UseService("ollama"); };
            save.Click += async delegate {
                if (model.Text.Trim().Length == 0) { status.Text = "Enter a model name."; return; }
                ActionResult r = await Call<ActionResult>("settings", new { model = model.Text.Trim() }, 8);
                status.Text = r == null ? "Agent offline." : r.message;
            };
            return Card(root);
        }

        UIElement ProviderCard(ProviderItem item)
        {
            Button use = MakeButton(item.active ? "In use" : "Use", item.active ? "Ghost" : "Pill");
            use.IsEnabled = !item.active;
            var root = new StackPanel();
            root.Children.Add(Header(item.name, item.custom ? "Any service with an OpenAI-compatible API" : item.base_url, use));

            TextBox baseUrl = null;
            if (item.custom) {
                baseUrl = new TextBox { Text = item.base_url ?? "" };
                root.Children.Add(Row("Base URL", baseUrl, null, null));
            }
            var key1 = new PasswordBox();
            var key2 = new PasswordBox();
            var clear1 = new CheckBox { Content = "Remove", Margin = new Thickness(0), VerticalAlignment = VerticalAlignment.Center, IsEnabled = !String.IsNullOrEmpty(item.key1) };
            var clear2 = new CheckBox { Content = "Remove", Margin = new Thickness(0), VerticalAlignment = VerticalAlignment.Center, IsEnabled = !String.IsNullOrEmpty(item.key2) };
            root.Children.Add(Row("Key 1", key1, Saved(item.key1), clear1));
            root.Children.Add(Row("Key 2", key2, Saved(item.key2), clear2));
            var model = new TextBox { Text = item.model ?? "" };
            Button list = MakeButton("List models", "Ghost");
            list.Margin = new Thickness(8, 0, 0, 0);
            root.Children.Add(Row("Model", model, null, list));
            ListBox picker = ModelPicker(model);
            root.Children.Add(picker);

            var status = new TextBlock { Foreground = muted, VerticalAlignment = VerticalAlignment.Center, TextWrapping = TextWrapping.Wrap, MaxWidth = 380 };
            var actions = new StackPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(70, 4, 0, 0) };
            Button save = MakeButton("Save", "Pill");
            Button test = MakeButton("Test", "Ghost");
            actions.Children.Add(save);
            actions.Children.Add(test);
            if (!String.IsNullOrEmpty(item.signup)) {
                Button signup = MakeButton("Get a key", "Ghost");
                string url = item.signup;
                signup.Click += delegate { try { Process.Start(url); } catch (Exception) { } };
                actions.Children.Add(signup);
            }
            actions.Children.Add(status);
            root.Children.Add(actions);

            string id = item.id;
            list.Click += async delegate { await FillModels(id, picker, status); };
            use.Click += async delegate { await UseService(id); };
            test.Click += async delegate {
                status.Text = "Testing the saved key…";
                ActionResult r = await Call<ActionResult>("providers/test", new { id = id }, 75);
                status.Text = r == null ? "Agent offline." : r.message;
            };
            save.Click += async delegate {
                status.Text = "Saving…";
                var body = new {
                    id = id, key1 = key1.Password, key2 = key2.Password, model = model.Text,
                    base_url = baseUrl == null ? null : baseUrl.Text,
                    clear1 = clear1.IsChecked == true, clear2 = clear2.IsChecked == true
                };
                ActionResult r = await Call<ActionResult>("providers/save", body, 10);
                if (r == null) { status.Text = "Agent offline."; return; }
                if (!r.ok) { status.Text = r.message; return; }
                key1.Clear();
                key2.Clear();
                await LoadKeys();
                SetText("KeysStatus", item.name + " saved.");
            };
            return Card(root);
        }

        // ----- Settings -----
        async Task LoadSettings()
        {
            SettingsInfo s = await Call<SettingsInfo>("settings", null, 8);
            if (s == null) { SetText("SetStatus", "The TUF agent is offline."); return; }
            Get<RadioButton>("SetFull").IsChecked = s.approval == "full";
            Get<RadioButton>("SetTrusted").IsChecked = s.approval == "trusted";
            Get<RadioButton>("SetAsk").IsChecked = s.approval != "full" && s.approval != "trusted";
            Get<CheckBox>("SetAskScreen").IsChecked = s.ask_before_screen;
            Get<CheckBox>("SetSpeak").IsChecked = s.speak_replies;
            Get<TextBox>("SetModel").Text = s.model ?? "";
            Get<TextBox>("SetVision").Text = s.vision_model ?? "";
            Get<TextBox>("SetSteps").Text = s.max_steps.ToString(CultureInfo.InvariantCulture);
            Get<TextBox>("SetKeep").Text = s.keep_model_minutes.ToString(CultureInfo.InvariantCulture);
            Get<CheckBox>("SetLow").IsChecked = s.low_memory;
            Get<CheckBox>("SetThink").IsChecked = s.think;
            Get<TextBox>("SetCtx").Text = s.num_ctx.ToString(CultureInfo.InvariantCulture);
            SetText("SetStatus", "");
        }

        async Task SaveSettings()
        {
            int steps;
            if (!int.TryParse(Get<TextBox>("SetSteps").Text.Trim(), out steps) || steps < 1 || steps > 50) {
                SetText("SetStatus", "Most steps must be a number from 1 to 50.");
                return;
            }
            int keep;
            if (!int.TryParse(Get<TextBox>("SetKeep").Text.Trim(), out keep) || keep < 0 || keep > 60) {
                SetText("SetStatus", "Minutes to keep the model must be a number from 0 to 60.");
                return;
            }
            int ctx;
            if (!int.TryParse(Get<TextBox>("SetCtx").Text.Trim(), out ctx) || ctx < 2048 || ctx > 32768) {
                SetText("SetStatus", "Model working memory must be a number from 2048 to 32768.");
                return;
            }
            string model = Get<TextBox>("SetModel").Text.Trim();
            if (model.Length == 0) { SetText("SetStatus", "Enter the local model, e.g. qwen3:4b."); return; }
            var body = new {
                approval = Get<RadioButton>("SetFull").IsChecked == true ? "full"
                         : Get<RadioButton>("SetTrusted").IsChecked == true ? "trusted" : "ask",
                ask_before_screen = Get<CheckBox>("SetAskScreen").IsChecked == true,
                speak_replies = Get<CheckBox>("SetSpeak").IsChecked == true,
                max_steps = steps,
                keep_model_minutes = keep,
                low_memory = Get<CheckBox>("SetLow").IsChecked == true,
                think = Get<CheckBox>("SetThink").IsChecked == true,
                num_ctx = ctx,
                model = model,
                vision_model = Get<TextBox>("SetVision").Text.Trim()
            };
            ActionResult r = await Call<ActionResult>("settings", body, 8);
            SetText("SetStatus", r == null ? "The TUF agent is offline." : r.message);
        }
    }
}
