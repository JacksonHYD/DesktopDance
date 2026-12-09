using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Threading;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace DesktopDance
{
    /// <summary>
    /// 自检：DesktopDance.exe --selftest &lt;输出文件夹&gt;
    /// 第一部分是纯计算（奶蛙轮廓、笑声资源、节拍检测），有一项不对就返回 1。
    /// 第二部分是探测这台机器（读桌面、取图标、铺壁纸、离屏画一张图），只记录，不影响结果。
    /// 不开窗口、不注册热键、不接声卡——那些只能在真人面前的 Windows 上看。
    /// </summary>
    public static class SelfTest
    {
        static readonly StringBuilder report = new StringBuilder();
        static bool failed;

        static void Line(string s) { report.AppendLine(s); }
        static void Check(bool ok, string what) { Line((ok ? "[通过] " : "[失败] ") + what); if (!ok) failed = true; }

        public static int Run(string outDir, bool logicOnly)
        {
            try { Directory.CreateDirectory(outDir); } catch { }
            Line("桌面图标跳舞 Windows 版 · 自检 · " + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss"));
            Line("系统：" + Environment.OSVersion.VersionString);
            Line("");
            Line("== 一、计算部分 ==");
            try { Logic(); }
            catch (Exception ex) { failed = true; Line("[失败] 计算部分抛出异常：" + ex); }

            if (!logicOnly)
            {
                Line("");
                Line("== 二、探测这台机器（只记录，不算通过或失败）==");
                LoadResult? res = null;
                try { res = Probe(); }
                catch (Exception ex) { Line("探测抛出异常：" + ex); }
                try { Render(outDir, res); }
                catch (Exception ex) { Line("离屏渲染抛出异常：" + ex); }
                try { PanelProbe(outDir, res); }
                catch (Exception ex) { Line("控制窗口排版探测抛出异常：" + ex); }
            }
            L.Current = Lang.Zh;

            Line("");
            Line(failed ? "结论：计算部分有失败项。" : "结论：计算部分全部通过。窗口层级、热键、系统声音没有在这里测。");
            try { File.WriteAllText(Path.Combine(outDir, "selftest.txt"), report.ToString(), new UTF8Encoding(true)); } catch { }
            return failed ? 1 : 0;
        }

        static bool Finite(double v) => !double.IsNaN(v) && !double.IsInfinity(v);

        static Pose[] GridHomes(int n, double w, double h)
        {
            var p = new Pose[n];
            int rows = Math.Max(1, (int)((h - 60) / 100));
            for (int i = 0; i < n; i++)
                p[i] = new Pose(new Vec(40 + (i / rows) * 76, h - 60 - (i % rows) * 100), 0, 1, 1, 1, i);
            return p;
        }

        static void Logic()
        {
            using Stream? soundtrack = typeof(NaiwaSound).Assembly.GetManifestResourceStream("naiwa-laugh.wav");
            Span<byte> header = stackalloc byte[12];
            bool hasSoundtrack = false;
            if (soundtrack != null && soundtrack.Length > header.Length)
            {
                soundtrack.ReadExactly(header);
                hasSoundtrack = header[..4].SequenceEqual("RIFF"u8) && header[8..].SequenceEqual("WAVE"u8);
            }
            Check(hasSoundtrack, "内置笑声是可读取的 WAV 资源");

            var stages = new (string name, RectD r)[]
            {
                ("全屏", new RectD(56, 40, 1920 - 112, 1040 - 70)),
                ("竖屏", new RectD(697, 40, 525, 1040 - 70)),
            };
            foreach (int n in new[] { 5, 12, 48, 96, DanceController.MaxTargetCount })
            {
                foreach (var (sname, rect) in stages)
                {
                    var clock = new BeatClock();
                    var silent = new BeatAnalyzer.Features();
                    bool ok = true;
                    double minX = 1e9, maxX = -1e9, minY = 1e9, maxY = -1e9;
                    double t = 0;
                    for (int f = 0; f < 1500; f++)
                    {
                        double dt = 1.0 / 60;
                        t += dt;
                        clock.Update(dt, t, silent, 1);
                        Pose[] poses = NaiwaOutline.Clip.Poses(n, clock.Beat, rect, 48, 1);
                        if (poses.Length != n) ok = false;
                        foreach (Pose p in poses)
                        {
                            if (!Finite(p.P.X) || !Finite(p.P.Y) || !Finite(p.Rot) || !Finite(p.Sx) || !Finite(p.Sy) || !Finite(p.Alpha)) ok = false;
                            if (p.Sx <= 0 || p.Sy <= 0 || p.Sx > 4 || p.Sy > 4) ok = false;
                            minX = Math.Min(minX, p.P.X); maxX = Math.Max(maxX, p.P.X);
                            minY = Math.Min(minY, p.P.Y); maxY = Math.Max(maxY, p.P.Y);
                        }
                    }
                    // 允许略微出界（外层会夹回安全范围），但不能飞到几个屏幕外
                    bool inRange = minX > -1500 && maxX < 3500 && minY > -1500 && maxY < 2600;
                    Check(ok && inRange, "奶蛙大笑 · " + sname + " · " + n + " 个图标：25 秒，数字正常，范围 x " +
                          minX.ToString("0") + "～" + maxX.ToString("0") + "，y " + minY.ToString("0") + "～" + maxY.ToString("0"));
                }
            }

            foreach (var (sname, rect) in stages)
            {
                NaiwaOutline frog = NaiwaOutline.Clip;
                double loopBeats = frog.Beats;
                Pose[] rest = frog.Poses(48, 0, rect, 48, 2);
                Pose[] laugh = frog.Poses(48, 2.25 * 2, rect, 48, 2);
                Pose[] beforeRepeat = frog.Poses(48, loopBeats - 0.0001, rect, 48, 2);
                Pose[] repeat = frog.Poses(48, loopBeats, rect, 48, 2);
                double restTop = double.MinValue, laughTop = double.MinValue;
                bool loops = true, fits = true;
                for (int i = 0; i < rest.Length; i++)
                {
                    restTop = Math.Max(restTop, rest[i].P.Y);
                    laughTop = Math.Max(laughTop, laugh[i].P.Y);
                    loops &= M.Hypot(repeat[i].P.X - rest[i].P.X, repeat[i].P.Y - rest[i].P.Y) < 0.001;
                    loops &= M.Hypot(beforeRepeat[i].P.X - rest[i].P.X, beforeRepeat[i].P.Y - rest[i].P.Y) < 0.1;
                }
                foreach (double amp in new[] { 0.3, 2.0 })
                {
                    for (int frame = 0; frame < 240; frame++)
                    {
                        foreach (Pose p in frog.Poses(DanceController.MaxTargetCount, frame * loopBeats / 240, rect, 48, amp))
                        {
                            double radius = 24 * p.Sx;
                            fits &= p.P.X - radius >= rect.MinX && p.P.X + radius <= rect.MaxX
                                 && p.P.Y - radius >= rect.MinY && p.P.Y + radius <= rect.MaxY && p.Sx <= 0.68;
                        }
                    }
                }
                Pose[] small = frog.Poses(48, 0, rect, 48, 0.3);
                bool zooms = Math.Abs(small[0].P.Y - rect.MidY) < Math.Abs(rest[0].P.Y - rect.MidY);
                int display = NaiwaOutline.DisplayCount(32, 32);
                Pose[] lipsClosed = frog.Poses(display, 0, rect, 48, 0.3);
                Pose[] lipsOpen = frog.Poses(display, 4.5, rect, 48, 0.3);
                double MouthHeight(Pose[] poses)
                {
                    double bottom = double.MaxValue, top = double.MinValue;
                    for (int i = poses.Length - 10; i < poses.Length; i++)
                    {
                        bottom = Math.Min(bottom, poses[i].P.Y);
                        top = Math.Max(top, poses[i].P.Y);
                    }
                    return top - bottom;
                }
                bool faceOpens = MouthHeight(lipsOpen) > MouthHeight(lipsClosed) * 2
                              && lipsOpen[^1].Sx < lipsOpen[0].Sx;
                int maximum = DanceController.MaxTargetCount;
                bool fill = display == 64 && lipsOpen.Length == display && NaiwaOutline.DisplayCount(72, maximum) == maximum;
                Check(restTop > laughTop && loops && fits && zooms && faceOpens && fill && Math.Abs(loopBeats / 2 - 4.30) < 0.0001,
                      "奶蛙大笑 · " + sname + "：轮廓随动作弯腰，小图标绘制张嘴，32 个来源复用到 64 个位置，4.30 秒接回首帧");
            }

            // 3. 节拍检测：合成一段 128 BPM 的底鼓，看能不能跟上
            {
                const double sr = 48000, bpm = 128;
                var an = new BeatAnalyzer();
                var clock = new BeatClock();
                int chunk = 480;
                var buf = new float[chunk];
                var rnd = new Random(7);
                double period = 60 / bpm;
                long total = (long)(sr * 14);
                for (long pos = 0; pos < total; pos += chunk)
                {
                    for (int i = 0; i < chunk; i++)
                    {
                        double ts = (pos + i) / sr;
                        double since = ts % period;
                        double kick = 0.6 * Math.Exp(-since / 0.09) * Math.Sin(2 * Math.PI * 100 * since);
                        buf[i] = (float)(kick + (rnd.NextDouble() - 0.5) * 0.01);
                    }
                    double start = pos / sr, now = (pos + chunk) / sr;
                    an.Process(buf, chunk, sr, start);
                    clock.Update(chunk / sr, now, an.Drain(now), 1);
                }
                Line("    合成 128 BPM 底鼓 14 秒 → 检出 " + clock.Bpm.ToString("0.0") + " BPM，" + an.DebugSummary());
                Check(Math.Abs(clock.Bpm - bpm) < 6, "节拍检测能跟上 128 BPM");
                Check(clock.Locked, "有声音时处于「跟随」状态");
                var quiet = new BeatClock();
                var none = new BeatAnalyzer.Features();
                for (int i = 0; i < 600; i++) quiet.Update(1.0 / 60, i / 60.0, none, 1);
                Check(Math.Abs(quiet.Beat - 20) < 0.01 && Math.Abs(quiet.Bpm - 120) < 0.01, "没声音时是 120 BPM 的内置节拍（10 秒走 20 拍）");
            }
            Check(L.Parse("zh") == Lang.Zh && L.Parse("EN") == Lang.En && L.Parse("") == null && L.Parse("fr") == null && L.Parse(null) == null
                  && L.Code(Lang.Zh) == "zh" && L.Code(Lang.En) == "en", "界面语言：设置文件里的 zh / en 能读能写，别的值当作没选过");
        }

        /// <summary>
        /// 不显示窗口，把控制窗口按中文、英文各排一遍版，各存一张图（panel-zh.png / panel-en.png），
        /// 并记下有没有哪一行比窗口宽。只记录，不算通过或失败——真正显示出来什么样还是要在 Windows 上看。
        /// </summary>
        static void PanelProbe(string outDir, LoadResult? res)
        {
            var controller = new DanceController(Dispatcher.CurrentDispatcher);
            var panel = new PanelWindow(controller, new Settings { NoSave = true });
            // 把刚才探测到的桌面图标告诉它，这样图上的状态文字就是这台机器上「就绪」时真正会显示的样子
            if (res != null)
            {
                controller.SelfTestSetDesktopCount(res.DesktopCount);
            }
            foreach (Lang lg in new[] { Lang.Zh, Lang.En })
            {
                var notes = new List<string>();
                BitmapSource bmp = panel.SelfTestRender(lg, notes);
                string name = "panel-" + L.Code(lg) + ".png";
                var enc = new PngBitmapEncoder();
                enc.Frames.Add(BitmapFrame.Create(bmp));
                using (var fs = File.Create(Path.Combine(outDir, name))) enc.Save(fs);
                Line("  控制窗口（" + (lg == Lang.Zh ? "中文" : "English") + "）：" + bmp.PixelWidth + "x" + bmp.PixelHeight + "，" + string.Join("；", notes) + "，图片 " + name);
            }
            L.Current = Lang.Zh;
        }

        static LoadResult? Probe()
        {
            LoadResult? res = null;
            Exception? err = null;
            var th = new Thread(() =>
            {
                try { res = DesktopLoader.Load(48); }
                catch (Exception ex) { err = ex; }
            });
            th.SetApartmentState(ApartmentState.STA);
            th.IsBackground = true;
            th.Start();
            if (!th.Join(TimeSpan.FromSeconds(90))) { Line("读桌面 90 秒没返回，放弃"); return null; }
            if (err != null) { Line("读桌面抛出异常：" + err); return null; }
            if (res == null) return null;
            foreach (string d in res.Diag) Line("  " + d);
            int withIcon = res.Items.FindAll(it => it.Icon != null).Count;
            Line("  共 " + res.Items.Count + " 个图标（桌面 " + res.DesktopCount + "，借用 " + (res.Items.Count - res.DesktopCount) + "），取到图片 " + withIcon + " 个");
            Line("  图标位置：" + (res.PositionsFromShell ? "从资源管理器读到了" : "没读到"));
            Line("  " + (res.CurtainNote.Length > 0 ? res.CurtainNote : "遮罩：无"));
            for (int i = 0; i < res.Items.Count && i < 8; i++)
            {
                DancerItem it = res.Items[i];
                Line("    " + (it.IsGuest ? "借用 " : "桌面 ") + it.Name + (it.HasPos ? "  中心 (" + it.PxX.ToString("0") + "," + it.PxY.ToString("0") + ")" : "") +
                     (it.Icon != null ? "  图片 " + it.Icon.PixelWidth + "x" + it.Icon.PixelHeight + " " + it.Icon.Format : "  没有图片"));
            }
            return res;
        }

        /// <summary>离屏画出奶蛙轮廓的一帧，存成图片，人可以看一眼对不对。</summary>
        static void Render(string outDir, LoadResult? res)
        {
            double scale = res != null ? res.Screen.Scale : 1;
            double w = res != null ? res.Screen.MonW / scale : 1920, h = res != null ? res.Screen.MonH / scale : 1080;
            double iconDip = res != null ? res.IconDip : 48;
            var items = new List<DancerItem>();
            if (res != null) items.AddRange(res.Items);
            for (int i = items.Count; i < 48; i++) items.Add(new DancerItem { Name = "图标 " + (i + 1), IsGuest = true });
            Pose[] home = GridHomes(items.Count, w, h);
            for (int i = 0; i < items.Count; i++)
            {
                if (items[i].HasPos) home[i].P = items[i].Home;
            }
            var host = new StageHost(w, h, iconDip, (res != null ? res.CellW : 76) - 6, 1.0, items);
            host.SetCurtain(res?.Curtain, res != null ? res.CurtainColor : Color.FromRgb(32, 36, 48));
            host.SetLabelsVisible(true);
            host.Apply(home);
            Save(host, Path.Combine(outDir, "0-home.jpg"));

            var rect = new RectD(56, 40 + 48, w - 112, h - 48 - 70);
            Pose[] poses = NaiwaOutline.Clip.Poses(items.Count, 4.5, rect, iconDip, 1);
            host.SetLabelsVisible(false);
            host.Apply(poses);
            Save(host, Path.Combine(outDir, "1-naiwa.jpg"));
            Line("  离屏渲染：已画出原位和奶蛙轮廓（" + (int)w + "x" + (int)h + "），图片在输出文件夹里");
        }

        static void Save(StageHost host, string path)
        {
            RenderTargetBitmap bmp = host.RenderToBitmap();
            var enc = new JpegBitmapEncoder { QualityLevel = 85 };
            enc.Frames.Add(BitmapFrame.Create(bmp));
            using var fs = File.Create(path);
            enc.Save(fs);
        }
    }
}
