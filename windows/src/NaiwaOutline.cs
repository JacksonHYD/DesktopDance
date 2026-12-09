using System;
using System.IO;
using System.Text.Json;

namespace DesktopDance
{
    /// <summary>逐帧保存描边上的点。应用只渲染桌面图标。</summary>
    internal sealed class NaiwaOutline
    {
        public static NaiwaOutline Clip { get; } = new NaiwaOutline();

        readonly record struct Frame(int StartMs, Vec[] Points);

        readonly Frame[] frames;
        readonly int width, height, outerCount, durationMs;

        // 默认节拍为 120 BPM，按原动图时长播放。音乐和速度滑块共用原有节拍时钟。
        public double Beats => durationMs / 500.0;

        NaiwaOutline()
        {
            using Stream stream = typeof(NaiwaOutline).Assembly.GetManifestResourceStream("naiwa-outline.json")
                ?? throw new InvalidDataException("The Laughing Frog outline was not embedded.");
            using var document = JsonDocument.Parse(stream);
            JsonElement root = document.RootElement;
            width = root.GetProperty("width").GetInt32();
            height = root.GetProperty("height").GetInt32();
            outerCount = root.GetProperty("outerCount").GetInt32();
            JsonElement rows = root.GetProperty("frames");
            frames = new Frame[rows.GetArrayLength()];
            int pointCount = (rows[0].GetArrayLength() - 1) / 2;
            if (width <= 0 || height <= 0 || outerCount < 3 || pointCount <= outerCount)
                throw new InvalidDataException("Invalid Laughing Frog outline dimensions.");
            int elapsed = 0, frame = 0;
            foreach (JsonElement row in rows.EnumerateArray())
            {
                int delay = row[0].GetInt32();
                if (delay <= 0 || row.GetArrayLength() != 1 + 2 * pointCount)
                    throw new InvalidDataException("Invalid Laughing Frog outline frame.");
                var points = new Vec[pointCount];
                for (int i = 0; i < points.Length; i++)
                    points[i] = new Vec(row[2 * i + 1].GetInt32() - width * 0.5, height * 0.5 - row[2 * i + 2].GetInt32());
                frames[frame++] = new Frame(elapsed, points);
                elapsed += delay;
            }
            durationMs = elapsed;
        }

        public Pose[] Poses(int count, double beat, RectD stage, double iconSize, double amplitude)
        {
            double time = beat * 500 % durationMs;
            if (time < 0) time += durationMs;
            int i = 0;
            while (i + 1 < frames.Length && frames[i + 1].StartMs <= time) i++;
            Frame from = frames[i], to = frames[(i + 1) % frames.Length];
            double until = i + 1 == frames.Length ? durationMs : to.StartMs;
            double mix = (time - from.StartMs) / (until - from.StartMs);

            // 幅度调整整幅轮廓的大小，保留动图里各部位的相对位置。
            double zoom = amplitude < 1 ? M.Lerp(0.76, 0.94, M.Clamp((amplitude - 0.3) / 0.7, 0, 1))
                                        : M.Lerp(0.94, 1, M.Clamp(amplitude - 1, 0, 1));
            double fit = Math.Min(stage.W / width, stage.H / height) * zoom;
            double scale = Math.Min(0.68, fit * height / (iconSize * (16 + 0.22 * count)));
            var center = new Vec(stage.MidX, stage.MidY);
            int insideCount = from.Points.Length - outerCount;
            int placeOnOuter = Math.Max(count - insideCount, Math.Max(1, (int)M.Round(count * 0.625)));

            var poses = new Pose[count];
            for (int j = 0; j < count; j++)
            {
                Vec point;
                if (j < placeOnOuter)
                {
                    double slot = (double)j * outerCount / placeOnOuter;
                    int index = (int)M.Round(slot) % outerCount;
                    point = M.Lerp(from.Points[index], to.Points[index], mix);
                    if (placeOnOuter > outerCount)
                    {
                        int left = (int)slot;
                        int right = (left + 1) % outerCount;
                        point = M.Lerp(M.Lerp(from.Points[left], to.Points[left], mix),
                                       M.Lerp(from.Points[right], to.Points[right], mix), slot - left);
                    }
                }
                else
                {
                    int index = outerCount + j - placeOnOuter;
                    point = M.Lerp(from.Points[index], to.Points[index], mix);
                }
                poses[j] = new Pose(center + point * fit, 0, scale, scale, 1, j);
            }
            return poses;
        }
    }
}
