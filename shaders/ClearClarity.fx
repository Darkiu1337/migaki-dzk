// ClearClarity — edge-stopped bilateral multi-scale local contrast lift for
// soft or hazy 3D scenes and pre-rendered CGI.
// Single technique, no depth, no uniforms (works in vkBasalt and gamescope
// --reshade-effect). Runs after DLS in the Clear_Restore* chains to add depth
// and mid-scale separation without CAS/unsharp silhouette halos.

texture ClearClarity_Input : COLOR;

sampler SampInput
{
	Texture = ClearClarity_Input;
	MagFilter = LINEAR;
	MinFilter = LINEAR;
	MipFilter = LINEAR;
	AddressU = CLAMP;
	AddressV = CLAMP;
	SRGBTexture = FALSE;
};

void ClearClarity_VS(uint id : SV_VertexID, out float4 pos : SV_Position, out float2 uv : TEXCOORD0)
{
	uv = float2((id << 1) & 2, id & 2);
	pos = float4(uv * float2(2.0, -2.0) + float2(-1.0, 1.0), 0.0, 1.0);
}

float ClearClarity_Luma(float3 c)
{
	return dot(c, float3(0.2126, 0.7152, 0.0722));
}

float ClearClarity_Tap(float2 uv, float2 rcp, float2 off, float centerL, float spatialW, inout float wSum)
{
	float3 sc = tex2Dlod(SampInput, float4(uv + off * rcp, 0, 0)).rgb;
	float sl = ClearClarity_Luma(sc);
	float diff = sl - centerL;
	// Strong range falloff stops high-contrast silhouettes from haloing.
	float rangeW = exp(-(diff * diff) / (2.0 * 0.08 * 0.08));
	float w = spatialW * rangeW;
	wSum += w;
	return sl * w;
}

void ClearClarity_PS(float4 vpos : SV_Position, float2 uv : TEXCOORD0, out float4 Out : SV_Target0)
{
	float3 c = tex2Dlod(SampInput, float4(uv, 0, 0)).rgb;
	float luma = ClearClarity_Luma(c);
	float2 rcp = float2(BUFFER_RCP_WIDTH, BUFFER_RCP_HEIGHT);

	float wSum = 1.0;
	float lSum = luma;

	// Inner ring (radius 2.5 px, 6 taps)
	float r1 = 2.5;
	float w1 = 0.75;
	lSum += ClearClarity_Tap(uv, rcp, float2( r1,       0.0),         luma, w1, wSum);
	lSum += ClearClarity_Tap(uv, rcp, float2(-r1,       0.0),         luma, w1, wSum);
	lSum += ClearClarity_Tap(uv, rcp, float2( r1 * 0.5,  r1 * 0.866), luma, w1, wSum);
	lSum += ClearClarity_Tap(uv, rcp, float2(-r1 * 0.5,  r1 * 0.866), luma, w1, wSum);
	lSum += ClearClarity_Tap(uv, rcp, float2( r1 * 0.5, -r1 * 0.866), luma, w1, wSum);
	lSum += ClearClarity_Tap(uv, rcp, float2(-r1 * 0.5, -r1 * 0.866), luma, w1, wSum);

	// Outer ring (radius 5.5 px, 6 taps, rotated 30 deg)
	float r2 = 5.5;
	float w2 = 0.45;
	lSum += ClearClarity_Tap(uv, rcp, float2( 0.0,       r2),         luma, w2, wSum);
	lSum += ClearClarity_Tap(uv, rcp, float2( 0.0,      -r2),         luma, w2, wSum);
	lSum += ClearClarity_Tap(uv, rcp, float2( r2 * 0.866,  r2 * 0.5), luma, w2, wSum);
	lSum += ClearClarity_Tap(uv, rcp, float2(-r2 * 0.866,  r2 * 0.5), luma, w2, wSum);
	lSum += ClearClarity_Tap(uv, rcp, float2( r2 * 0.866, -r2 * 0.5), luma, w2, wSum);
	lSum += ClearClarity_Tap(uv, rcp, float2(-r2 * 0.866, -r2 * 0.5), luma, w2, wSum);

	float blurL = lSum / wSum;
	float delta = clamp(luma - blurL, -0.15, 0.15);

	// Protect crushed shadows and bright skin highlights.
	float midMask = saturate(4.0 * luma * (1.0 - luma));
	float boost = delta * 0.22 * midMask;

	// Apply proportionally to RGB so hue/saturation remain balanced.
	float scale = (luma > 0.001) ? ((luma + boost) / luma) : 1.0;
	float3 res = (luma > 0.001) ? (c * scale) : (c + boost);

	Out = float4(saturate(res), 1.0);
}

technique ClearClarity
{
	pass P1
	{
		VertexShader = ClearClarity_VS;
		PixelShader = ClearClarity_PS;
	}
}
