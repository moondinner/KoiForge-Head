Shader "STB/FixedIrisGaze" {
    Properties {
        _MainTex ("KK gaze input", 2D) = "white" {}
        _STBIris ("Fixed iris", 2D) = "white" {}
        _STBGazeGain ("Native to iris UV", Vector) = (1,1,0,0)
        _overtex1 ("KK highlight input", 2D) = "black" {}
        _overtex2 ("KK highlight input", 2D) = "black" {}
        _overcolor1 ("KK highlight color", Color) = (1,1,1,1)
        _overcolor2 ("KK highlight color", Color) = (1,1,1,1)
        _rotation ("KK rotation input", Float) = 0
    }
    SubShader {
        Tags { "Queue"="Transparent-10" "RenderType"="Transparent" }
        Pass {
            ZWrite Off
            Blend SrcAlpha OneMinusSrcAlpha
            CGPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #include "UnityCG.cginc"
            float4 _MainTex_ST;
            float4 _STBGazeGain;
            sampler2D _STBIris;
            struct Vertex { float4 vertex : POSITION; float2 uv : TEXCOORD0; };
            struct Fragment { float4 position : SV_POSITION; float2 uv : TEXCOORD0; };
            Fragment vert(Vertex input) {
                Fragment output;
                output.position = UnityObjectToClipPos(input.vertex);
                // KK writes offset = gaze - sizeDelta/2, scale = 1 + sizeDelta.
                float2 gaze = _MainTex_ST.zw + 0.5 * (_MainTex_ST.xy - 1.0);
                output.uv = input.uv + gaze * _STBGazeGain.xy;
                return output;
            }
            fixed4 frag(Fragment input) : SV_Target {
                return tex2D(_STBIris, input.uv);
            }
            ENDCG
        }
    }
    Fallback Off
}
