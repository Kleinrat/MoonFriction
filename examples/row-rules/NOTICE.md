# Example data

`cycles.csv` is a byte-for-byte copy of the seven-record MoonRainflow CLI output, published as `examples/mathworks-nine.cycles.csv` by Mr-Shi123/MoonRainflow at commit `8c22bca1c702183dfb978bae267b96ee71f2d4b1`. Its SHA-256 is `d490966de6504ffec912420e8a8c0706775d766afa3ac52c3004494cf0eaac6a`. The nine-reversal example is described in the upstream README. [Upstream output](https://github.com/Mr-Shi123/MoonRainflow/blob/8c22bca1c702183dfb978bae267b96ee71f2d4b1/examples/mathworks-nine.cycles.csv) · [Producer and sample description](https://github.com/Mr-Shi123/MoonRainflow/blob/8c22bca1c702183dfb978bae267b96ee71f2d4b1/README.md#L83-L101) · [Apache License 2.0 supplied by the upstream project](MoonRainflow-LICENSE.txt)

The comparison rules, inventory and temperature examples are supplied by MoonFriction. The replay changes one copy of the cycle file in a temporary directory and restores it afterward. The published MoonRainflow output passes the rule.

The browser trial also embeds an intentionally modified copy for the failure test. MoonFriction changes the end index on physical line 4 from 5 to 4 in that copy. The original `cycles.csv` is unchanged. The trial includes the Apache-2.0 terms and this notice.
