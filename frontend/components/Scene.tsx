import Image from "next/image";

/** 러비의 우체국 그림(AI로 만듦). 뜻은 옆의 글이 다 전하므로 alt는 비운다. 크기와 자르는 자리는 className으로 정한다. */
export default function Scene({
  name,
  sizes,
  className,
  preload,
}: {
  name: "desk" | "ask" | "sort" | "night";
  sizes: string;
  className: string;
  preload?: boolean;
}) {
  const [width, height] = name === "desk" ? [1968, 1110] : [925, 697];
  return <Image src={`/assets/post/${name}.webp`} alt="" width={width} height={height} sizes={sizes} preload={preload} className={`scene object-cover ${className}`} />;
}
