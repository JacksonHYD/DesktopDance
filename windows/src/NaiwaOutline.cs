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
        readonly int width, height, outerCount, faceCount, durationMs;

        // 默认节拍为 120 BPM，按原动图时长播放。音乐和速度滑块共用原有节拍时钟。
        public double Beats => durationMs / 500.0;
        public static int DisplayCount(int sourceCount, int requested) => sourceCount > 0 ? Math.Max(64, requested) : 0;

        NaiwaOutline()
        {
            using Stream stream = typeof(NaiwaOutline).Assembly.GetManifestResourceStream("naiwa-outline.json")
                ?? throw new InvalidDataException("The Laughing Frog outline was not embedded.");
            using var document = JsonDocument.Parse(stream);
            JsonElement root = document.RootElement;
            width = root.GetProperty("width").GetInt32();
            height = root.GetProperty("height").GetInt32();
            outerCount = root.GetProperty("outerCount").GetInt32();
            faceCount = root.GetProperty("faceCount").GetInt32();
            JsonElement rows = root.GetProperty("frames");
            frames = new Frame[rows.GetArrayLength()];
            int pointCount = (rows[0].GetArrayLength() - 1) / 2;
            if (width <= 0 || height <= 0 || outerCount < 3 || faceCount < 1 || pointCount <= outerCount + faceCount)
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
            double faceScale = Math.Min(scale * 0.68, fit * 7 / iconSize);
            var center = new Vec(stage.MidX, stage.MidY);
            int faceStart = from.Points.Length - faceCount;
            int visibleFace = Math.Min(faceCount, Math.Max(0, (count - 10) / 2));
            int bodyCount = count - visibleFace;
            int insideCount = faceStart - outerCount;
            int placeOnOuter = Math.Max(bodyCount - insideCount, Math.Max(1, (int)M.Round(bodyCount * 0.72)));
            var face = new Vec[visibleFace];
            for (int j = 0; j < face.Length; j++)
            {
                int index = faceStart + j * faceCount / visibleFace;
                face[j] = M.Lerp(from.Points[index], to.Points[index], mix);
            }

            var poses = new Pose[count];
            for (int j = 0; j < count; j++)
            {
                if (j >= bodyCount)
                {
                    poses[j] = new Pose(center + face[j - bodyCount] * fit, 0, faceScale, faceScale, 1, j);
                    continue;
                }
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
                // 靠近脸的外轮廓也略缩小，避免遮住眼睛和嘴边的图标。
                double nearest = 16;
                foreach (Vec feature in face)
                    nearest = Math.Min(nearest, M.Hypot(point.X - feature.X, point.Y - feature.Y));
                double bodyScale = scale * M.Lerp(0.52, 1, M.Smooth((nearest - 4) / 12));
                poses[j] = new Pose(center + point * fit, 0, bodyScale, bodyScale, 1, j);
            }
            return poses;
        }
    }
}
