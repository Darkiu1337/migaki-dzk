// ClearDeband — lightweight edge-preserving deband + anti-block dither for
// compressed / low-resolution 3D renders and older 3D engines.
// Single technique, no depth, no uniforms (works in vkBasalt and gamescope
// --reshade-effect). Runs before anti-aliasing and sharpening in the
// Clear_Restore* preset chains so gradients are cleaned before edge gain.

texture ClearDeband_Input : COLOR;

sampler SampInput
{
	Texture = ClearDeband_Input;
	MagFilter = LINEAR;
	MinFilter = LINEAR;
	MipFilter = LINEAR;
	AddressU = CLAMP;
	AddressV = CLAMP;
	SRGBTexture = FALSE;
};

void ClearDeband_VS(uint id : SV_VertexID, out float4 pos : SV_Position, out float2 uv : TEXCOORD0)
{
	uv = float2((id << 1) & 2, id & 2);
	pos = float4(uv * float2(2.0, -2.0) + float2(-1.0, 1.0), 0.0, 1.0);
}

float ClearDeband_IGN(float2 p)
{
	return frac(52.9829189 * frac(dot(p, float2(0.06711056, 0.00583715))));
}

void ClearDeband_PS(float4 vpos : SV_Position, float2 uv : TEXCOORD0, out float4 Out : SV_Target0)
{
	float3 c = tex2Dlod(SampInput, float4(uv, 0, 0)).rgb;
	float2 rcp = float2(BUFFER_RCP_WIDTH, BUFFER_RCP_HEIGHT);

	float h1 = ClearDeband_IGN(vpos.xy);
	float h2 = ClearDeband_IGN(vpos.xy + float2(17.3, 31.7));
	float angle = h1 * 6.2831853;
	float sa = sin(angle);
	float ca = cos(angle);
	float2 dir = float2(ca, sa);
	float2 ortho = float2(-sa, ca);

	// Two-ring rotated cross (radii ~12 px and ~24 px).
	float r1 = 12.0;
	float r2 = 24.0;
	float3 s0 = tex2Dlod(SampInput, float4(uv + dir * r1 * rcp, 0, 0)).rgb;
	float3 s1 = tex2Dlod(SampInput, float4(uv - dir * r1 * rcp, 0, 0)).rgb;
	float3 s2 = tex2Dlod(SampInput, float4(uv + ortho * r2 * rcp, 0, 0)).rgb;
	float3 s3 = tex2Dlod(SampInput, float4(uv - ortho * r2 * rcp, 0, 0)).rgb;

	float3 avg = (s0 + s1 + s2 + s3) * 0.25;
	float3 avgDiff = abs(c - avg);
	float avgMax = max(avgDiff.r, max(avgDiff.g, avgDiff.b));

	float3 d0 = abs(c - s0);
	float3 d1 = abs(c - s1);
	float3 d2 = abs(c - s2);
	float3 d3 = abs(c - s3);
	float mx = max(
		max(max(d0.r, max(d0.g, d0.b)), max(d1.r, max(d1.g, d1.b))),
		max(max(d2.r, max(d2.g, d2.b)), max(d3.r, max(d3.g, d3.b)))
	);

	// Blend only inside smooth gradients / flat 8x8 blocks; preserve real edges.
	float wAvg = 1.0 - smoothstep(0.010, 0.018, avgMax);
	float wMax = 1.0 - smoothstep(0.016, 0.028, mx);
	float w = wAvg * wMax;

	float3 res = lerp(c, avg, w);
	// Subtle 1-LSB triangular dither prevents re-quantization banding on 8-bit output.
	res += (h1 - h2) * (1.0 / 255.0);

	Out = float4(saturate(res), 1.0);
}

technique ClearDeband
{
	pass P1
	{
		VertexShader = ClearDeband_VS;
		PixelShader = ClearDeband_PS;
	}
}
