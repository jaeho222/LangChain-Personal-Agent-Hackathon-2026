import Image from "next/image";

const POSE = {
  gift: ["topo_gift", 265, 225, "네잎클로버를 안고 있는 러비"],
  review: ["topo_review", 269, 225, "안경을 쓰고 서류를 보는 러비"],
  wave: ["topo_wave", 270, 224, "손을 흔드는 러비"],
  comfort: ["topo_comfort", 268, 224, "별을 안고 앉아 있는 러비"],
  cheer: ["topo_cheer", 190, 218, "신나서 뛰는 러비"],
  fly: ["topo_fly", 230, 193, "날아가는 러비"],
} as const;

export default function Lovvy({ pose, height = 88 }: { pose: keyof typeof POSE; height?: number }) {
  const [file, w, h, alt] = POSE[pose];
  return (
    <Image src={`/assets/${file}.webp`} alt={alt} width={Math.round((w / h) * height)} height={height} unoptimized className="shrink-0" />
  );
}
