using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Threading;

namespace TufIsland
{
    internal sealed class AgentStatus
    {
        public bool online { get; set; }
        public double? cpu { get; set; }
        public double? ram { get; set; }
    }

    internal sealed class StudyReminder
    {
        public string text { get; set; }
    }

    internal sealed class AgentReply
    {
        public string answer { get; set; }
        public string error { get; set; }
    }

    internal sealed class AgentActivity
    {
        public string text { get; set; }
        public bool busy { get; set; }
    }

    internal sealed class Island
    {
        internal readonly Window Window;
        readonly string keyFile;
        readonly HttpClient http;
        readonly CancellationTokenSource lifetime = new CancellationTokenSource();
        readonly DispatcherTimer timer = new DispatcherTimer();
        readonly DispatcherTimer activityTimer = new DispatcherTimer();
        readonly Border shell;
        readonly Grid panel;
        readonly Button expand, send, mic;
        readonly TextBox prompt, answer;
        readonly TextBlock state, question, placeholder;
        readonly ScrollViewer conversation;
        readonly UIElement sendIcon, stopIcon;
        readonly System.Windows.Forms.NotifyIcon tray;
        readonly System.Windows.Forms.ToolStripMenuItem islandItem;
        Dashboard dashboard;
        readonly DispatcherTimer trimTimer = new DispatcherTimer();
        readonly DispatcherTimer studyTimer = new DispatcherTimer();

        [DllImport("kernel32.dll")]
        static extern bool SetProcessWorkingSetSize(IntPtr process, IntPtr minimum, IntPtr maximum);

        // Hands the island's unused memory back to Windows while it sits idle.
        internal static void TrimMemory()
        {
            try {
                GC.Collect();
                GC.WaitForPendingFinalizers();
                using (Process me = Process.GetCurrentProcess())
                    SetProcessWorkingSetSize(me.Handle, new IntPtr(-1), new IntPtr(-1));
            } catch (Exception) { }
        }
        bool expanded, waiting, listening, hasExchange, online, polling, activityPolling, closing, hidden;
        string connection = "Connecting";
        double lastCpu, lastRam;

        internal Island()
        {
            string data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "TUF");
            keyFile = Path.Combine(data, "private", "agent.env");
            http = new HttpClient(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false });
            http.BaseAddress = new Uri("http://127.0.0.1:8765/");
            // Individual requests have separate deadlines.
            http.Timeout = Timeout.InfiniteTimeSpan;
            using (Stream xaml = Assembly.GetExecutingAssembly().GetManifestResourceStream("Island.xaml"))
                Window = (Window)XamlReader.Load(xaml);
            shell = Get<Border>("Shell");
            panel = Get<Grid>("Panel");
            expand = Get<Button>("Expand");
            send = Get<Button>("Send");
            mic = Get<Button>("Mic");
            state = Get<TextBlock>("State");
            question = Get<TextBlock>("Question");
            answer = Get<TextBox>("Answer");
            prompt = Get<TextBox>("Prompt");
            placeholder = Get<TextBlock>("Placeholder");
            conversation = Get<ScrollViewer>("Conversation");
            sendIcon = Get<UIElement>("SendIcon");
            stopIcon = Get<UIElement>("StopIcon");
            expand.Click += delegate { SetExpanded(true); };
            Get<Button>("Collapse").Click += delegate { SetExpanded(false); };
            Get<Button>("Quit").Click += delegate { HideIsland(); };
            Get<Button>("DashButton").Click += delegate { OpenDashboard(); };
            send.Click += async delegate { await SendOrStop(); };
            mic.Click += async delegate { await Listen(); };
            prompt.TextChanged += delegate { UpdateInput(); };
            prompt.KeyDown += async delegate(object sender, KeyEventArgs e) {
                if (e.Key == Key.Enter && !e.Handled) { e.Handled = true; if (!waiting) await SendMessage(false); }
            };
            Window.PreviewKeyDown += delegate(object sender, KeyEventArgs e) {
                if (e.Key == Key.Escape && expanded) { e.Handled = true; SetExpanded(false); }
            };
            // Clicking anywhere outside TUF folds it back into the pill.
            Window.Deactivated += delegate { if (expanded && !closing) SetExpanded(false); };
            Window.SizeChanged += delegate { Position(); UpdateBars(); };
            Window.Loaded += async delegate {
                Position(); UpdateInput(); timer.Start(); await Refresh();
            };
            timer.Interval = TimeSpan.FromSeconds(12);
            timer.Tick += async delegate { Position(); await Refresh(); };
            activityTimer.Interval = TimeSpan.FromSeconds(1);
            activityTimer.Tick += async delegate { await ShowActivity(); };
            tray = new System.Windows.Forms.NotifyIcon();
            tray.Text = "TUF";
            try { tray.Icon = System.Drawing.Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location); }
            catch (Exception) { tray.Icon = System.Drawing.SystemIcons.Application; }
            var menu = new System.Windows.Forms.ContextMenuStrip();
            menu.Items.Add("Open TUF", null, delegate { ShowIsland(true); });
            menu.Items.Add("Dashboard", null, delegate { OpenDashboard(); });
            menu.Items.Add("Free memory", null, async delegate { await FreeMemory(); });
            islandItem = new System.Windows.Forms.ToolStripMenuItem("Show island at the top", null, delegate {
                if (hidden) ShowIsland(false); else HideIsland();
            });
            islandItem.Checked = true;
            menu.Items.Add(islandItem);
            menu.Items.Add("Stop current task", null, async delegate { await StopTask(); });
            menu.Items.Add(new System.Windows.Forms.ToolStripSeparator());
            menu.Items.Add("Quit TUF island", null, delegate { Window.Close(); });
            tray.ContextMenuStrip = menu;
            tray.MouseClick += delegate(object sender, System.Windows.Forms.MouseEventArgs e) {
                if (e.Button != System.Windows.Forms.MouseButtons.Left) return;
                if (hidden || !expanded) ShowIsland(true); else SetExpanded(false);
            };
            tray.Visible = true;
            trimTimer.Interval = TimeSpan.FromSeconds(45);
            trimTimer.Tick += delegate { if (!expanded && !waiting && !listening) TrimMemory(); };
            trimTimer.Start();
            // Study deadlines: the agent answers once a day at most; show it as a tray message.
            studyTimer.Interval = TimeSpan.FromMinutes(2);
            studyTimer.Tick += async delegate {
                studyTimer.Interval = TimeSpan.FromMinutes(20);
                if (!online || waiting) return;
                try {
                    StudyReminder due = await Request<StudyReminder>("study/reminder", null, 5);
                    if (due != null && !string.IsNullOrEmpty(due.text))
                        tray.ShowBalloonTip(10000, "TUF study", due.text, System.Windows.Forms.ToolTipIcon.Info);
                } catch (Exception) { }
            };
            studyTimer.Start();
            // Opening TUF again (Start menu, startup) brings this island back instead of starting a second one.
            var wake = new EventWaitHandle(false, EventResetMode.AutoReset, @"Local\TUF.Island.Show");
            var listener = new Thread(() => {
                while (wake.WaitOne()) {
                    if (closing) return;
                    Window.Dispatcher.BeginInvoke(new Action(() => { if (!closing) ShowIsland(true); }));
                }
            });
            listener.IsBackground = true;
            listener.Start();
            Window.Closed += delegate {
                closing = true;
                trimTimer.Stop();
                studyTimer.Stop();
                tray.Visible = false;
                tray.Dispose();
                timer.Stop();
                activityTimer.Stop();
                lifetime.Cancel();
                http.Dispose();
                lifetime.Dispose();
            };
            Position();
        }

        T Get<T>(string name) where T : class { return (T)Window.FindName(name); }

        void Position()
        {
            Rect area = SystemParameters.WorkArea;
            double width = Window.ActualWidth > 0 ? Window.ActualWidth : 172;
            Window.Left = Math.Round(area.Left + (area.Width - width) / 2);
            Window.Top = area.Top + 3;
        }

        void SetExpanded(bool open)
        {
            expanded = open;
            expand.Visibility = open ? Visibility.Collapsed : Visibility.Visible;
            panel.Visibility = open ? Visibility.Visible : Visibility.Collapsed;
            timer.Interval = TimeSpan.FromSeconds(open ? 4 : 12);
            ResizeIsland();
            if (open) {
                prompt.Focus();
                RefreshSoon();
            } else {
                expand.Focus();
            }
        }

        async void RefreshSoon() { await Refresh(); }

        void ShowIsland(bool open)
        {
            hidden = false;
            islandItem.Checked = true;
            Window.Show();
            Position();
            if (open) {
                SetExpanded(true);
                Window.Activate();
                prompt.Focus();
            }
        }

        void HideIsland()
        {
            if (expanded) SetExpanded(false);
            hidden = true;
            islandItem.Checked = false;
            Window.Hide();
            tray.ShowBalloonTip(3000, "TUF", "TUF is still here. Click the TUF icon in the tray to open it.", System.Windows.Forms.ToolTipIcon.None);
        }

        void OpenDashboard()
        {
            if (expanded) SetExpanded(false);
            if (dashboard == null) {
                try {
                    dashboard = new Dashboard(this);
                    dashboard.Window.Closed += delegate { dashboard = null; TrimMemory(); };
                    dashboard.Window.Show();
                } catch (Exception ex) {
                    dashboard = null;
                    MessageBox.Show("The dashboard couldn't open: " + ex.Message, "TUF", MessageBoxButton.OK, MessageBoxImage.Error);
                }
            } else {
                if (dashboard.Window.WindowState == WindowState.Minimized) dashboard.Window.WindowState = WindowState.Normal;
                dashboard.Window.Activate();
            }
        }

        internal async Task<string> FreeMemory()
        {
            string message;
            try {
                ActionResult reply = await Request<ActionResult>("free", new { }, 90);
                message = reply == null || String.IsNullOrEmpty(reply.message) ? "Done." : reply.message;
            } catch (Exception) {
                message = "The TUF agent isn't running, so it's already using no memory.";
            }
            TrimMemory();
            tray.ShowBalloonTip(5000, "TUF", message, System.Windows.Forms.ToolTipIcon.None);
            return message;
        }

        async Task StopTask()
        {
            if (!waiting) return;
            try { await Request<AgentReply>("cancel", new { }, 5); } catch (Exception) { }
        }

        void ResizeIsland()
        {
            Rect area = SystemParameters.WorkArea;
            double width = expanded ? Math.Min(380, Math.Max(190, area.Width - 18)) : 154;
            double height = expanded ? Math.Min(hasExchange ? 350 : 212, Math.Max(195, area.Height - 18)) : 44;
            shell.CornerRadius = new CornerRadius(expanded ? 29 : 22);
            AnimateDimension(FrameworkElement.WidthProperty, width);
            AnimateDimension(FrameworkElement.HeightProperty, height);
        }

        void AnimateDimension(DependencyProperty property, double target)
        {
            double current = (double)shell.GetValue(property);
            shell.BeginAnimation(property, null);
            shell.SetValue(property, target);
            if (Math.Abs(current - target) < .1 || !SystemParameters.ClientAreaAnimation) return;
            var animation = new DoubleAnimation(current, target, TimeSpan.FromMilliseconds(210));
            animation.EasingFunction = new CubicEase { EasingMode = EasingMode.EaseOut };
            animation.FillBehavior = FillBehavior.Stop;
            shell.BeginAnimation(property, animation);
        }

        string Token()
        {
            const string prefix = "TUF_TOKEN=";
            string line = File.ReadAllText(keyFile, Encoding.ASCII).Trim();
            if (line.Length != prefix.Length + 64 || !line.StartsWith(prefix, StringComparison.Ordinal))
                throw new InvalidDataException("Invalid agent credential.");
            string key = line.Substring(prefix.Length);
            foreach (char c in key)
                if (!Uri.IsHexDigit(c)) throw new InvalidDataException("Invalid agent credential.");
            return key;
        }

        // GET when body is null, otherwise POST the body as JSON.
        internal async Task<T> Request<T>(string path, object body, int seconds)
        {
            using (var request = new HttpRequestMessage(body == null ? HttpMethod.Get : HttpMethod.Post, path))
            using (var deadline = CancellationTokenSource.CreateLinkedTokenSource(lifetime.Token))
            {
                deadline.CancelAfter(TimeSpan.FromSeconds(seconds));
                request.Headers.Add("X-Tuf-Token", Token());
                var json = new JavaScriptSerializer();
                if (body != null)
                    request.Content = new StringContent(json.Serialize(body), Encoding.UTF8, "application/json");
                using (var response = await http.SendAsync(request, deadline.Token)) {
                    if (response.StatusCode == HttpStatusCode.Unauthorized)
                        throw new UnauthorizedAccessException("Check the agent credential.");
                    if (response.StatusCode == HttpStatusCode.Conflict)
                        throw new InvalidOperationException("TUF is still working on the last request.");
                    response.EnsureSuccessStatusCode();
                    return json.Deserialize<T>(await response.Content.ReadAsStringAsync());
                }
            }
        }

        async Task Refresh()
        {
            if (polling || closing) return;
            polling = true;
            try {
                AgentStatus sample = await Request<AgentStatus>("status", null, 4);
                if (closing) return;
                if (sample == null || !sample.online || !Valid(sample.cpu) || !Valid(sample.ram))
                    throw new InvalidDataException("Invalid agent status.");
                online = true; connection = "Connected";
                lastCpu = sample.cpu.Value; lastRam = sample.ram.Value;
            } catch (Exception ex) {
                if (closing) return;
                online = false;
                connection = ex is UnauthorizedAccessException ? "Check agent credential"
                    : ex is FileNotFoundException || ex is DirectoryNotFoundException ? "Run TUF setup"
                    : "Agent offline";
            } finally { polling = false; }
            DrawState();
        }

        static bool Valid(double? value)
        {
            return value.HasValue && value >= 0 && value <= 100;
        }

        void DrawState()
        {
            Brush light = listening ? Brushes.Tomato : waiting ? Brushes.Plum : online ? Brushes.Aquamarine : Brushes.DarkGray;
            Get<System.Windows.Shapes.Ellipse>("Lamp").Fill = light;
            Get<System.Windows.Shapes.Ellipse>("CompactLamp").Fill = light;
            state.Text = listening ? "Listening…" : waiting ? "Working · Ctrl+Alt+Q stops" : connection;
            state.ToolTip = online ? "Local Windows agent" : "Open TUF from the Start menu to start the agent.";
            expand.ToolTip = "Open TUF · " + state.Text;
            Get<TextBlock>("Cpu").Text = online ? Percent(lastCpu) : "—";
            Get<TextBlock>("Ram").Text = online ? Percent(lastRam) : "—";
            UpdateBars();
            UpdateInput();
        }

        static string Percent(double value) { return value.ToString("0.#", CultureInfo.CurrentCulture) + "%"; }

        void UpdateBars()
        {
            Get<Border>("CpuBar").Width = Get<Border>("CpuTrack").ActualWidth * (online ? lastCpu : 0) / 100;
            Get<Border>("RamBar").Width = Get<Border>("RamTrack").ActualWidth * (online ? lastRam : 0) / 100;
        }

        void UpdateInput()
        {
            placeholder.Visibility = prompt.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
            placeholder.Text = listening ? "Listening… speak now" : waiting ? "Working… press ■ to stop" : "Ask TUF…";
            send.IsEnabled = waiting || (online && !listening && !String.IsNullOrWhiteSpace(prompt.Text));
            send.ToolTip = waiting ? "Stop the task" : "Send (Enter)";
            sendIcon.Visibility = waiting ? Visibility.Collapsed : Visibility.Visible;
            stopIcon.Visibility = waiting ? Visibility.Visible : Visibility.Collapsed;
            mic.IsEnabled = online && !waiting && !listening;
        }

        void ShowAnswer(string questionText, string answerText)
        {
            hasExchange = true;
            question.Text = questionText;
            answer.Text = answerText;
            conversation.Visibility = Visibility.Visible;
            conversation.ScrollToTop();
            ResizeIsland();
        }

        async Task SendOrStop()
        {
            if (waiting) { await StopTask(); return; }
            await SendMessage(false);
        }

        async Task Listen()
        {
            if (closing || waiting || listening || !online) return;
            listening = true;
            DrawState();
            string heard = null;
            try {
                AgentReply reply = await Request<AgentReply>("listen", new { }, 45);
                if (closing) return;
                if (reply != null && !String.IsNullOrWhiteSpace(reply.error))
                    ShowAnswer("Voice", reply.error);
                else if (reply == null || String.IsNullOrWhiteSpace(reply.answer))
                    ShowAnswer("Voice", "I didn’t catch that. Click the mic and try again.");
                else
                    heard = reply.answer.Trim();
            } catch (Exception) {
                if (closing) return;
                ShowAnswer("Voice", "Voice input isn’t working. Check the agent and your microphone.");
            } finally {
                listening = false;
                if (!closing) DrawState();
            }
            if (heard != null) {
                prompt.Text = heard;
                await SendMessage(true);
            }
        }

        async Task ShowActivity()
        {
            if (activityPolling || closing || !waiting) return;
            activityPolling = true;
            try {
                AgentActivity now = await Request<AgentActivity>("activity", null, 3);
                if (waiting && now != null && !String.IsNullOrWhiteSpace(now.text))
                    answer.Text = now.text;
            } catch (Exception) {
            } finally { activityPolling = false; }
        }

        async Task SendMessage(bool fromVoice)
        {
            string message = prompt.Text.Trim();
            if (closing || waiting || !online || message.Length == 0) return;
            waiting = true;
            // The request moves up into the conversation area; the box empties for the next one.
            prompt.Clear();
            prompt.IsReadOnly = true;
            ShowAnswer(message, "Thinking…");
            DrawState();
            activityTimer.Start();
            try {
                AgentReply reply = await Request<AgentReply>("task", new { prompt = message, voice = fromVoice }, 1800);
                if (closing) return;
                if (reply == null || String.IsNullOrWhiteSpace(reply.answer))
                    throw new InvalidDataException("Empty answer.");
                answer.Text = reply.answer.Trim();
                if (!expanded) {
                    // Folded away while working: show the reply as a Windows notification.
                    string note = answer.Text.Length > 240 ? answer.Text.Substring(0, 237) + "..." : answer.Text;
                    tray.ShowBalloonTip(8000, "TUF", note, System.Windows.Forms.ToolTipIcon.None);
                }
            } catch (InvalidOperationException ex) {
                if (closing) return;
                answer.Text = ex.Message;
            } catch (Exception) {
                if (closing) return;
                answer.Text = "Couldn’t get a reply. Check that the TUF agent and Ollama are running, then send again.";
            } finally {
                activityTimer.Stop();
                waiting = false;
                if (!closing) {
                    prompt.IsReadOnly = false;
                    DrawState();
                    if (expanded) prompt.Focus();
                }
            }
        }
    }

    internal static class Program
    {
        [STAThread]
        static int Main()
        {
            bool first;
            using (var single = new Mutex(true, @"Local\TUF.Island", out first)) {
                if (!first) {
                    try { using (var wake = EventWaitHandle.OpenExisting(@"Local\TUF.Island.Show")) wake.Set(); }
                    catch (Exception) { }
                    return 0;
                }
                try {
                    var app = new Application();
                    app.ShutdownMode = ShutdownMode.OnMainWindowClose;
                    var island = new Island();
                    return app.Run(island.Window);
                } catch (Exception ex) {
                    MessageBox.Show(ex.Message, "TUF", MessageBoxButton.OK, MessageBoxImage.Error);
                    return 1;
                }
            }
        }
    }
}
