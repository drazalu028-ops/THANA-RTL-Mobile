module thana_reversible_alu (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       cin,
    input  wire [3:0] a_in,
    input  wire [3:0] b_in,
    output reg  [3:0] sum_out,
    output reg        cout_out,
    output wire [3:0] restored_a
);

    wire [4:0] carry;
    wire [3:0] rev_sum;
    reg  [1:0] phase_ctrl;
    reg  [4:0] shielded_bus;

    assign carry[0]   = cin;
    assign restored_a = a_in;

    genvar i;
    generate
        for (i = 0; i < 4; i = i + 1) begin : maj_uma_logic
            assign carry[i+1] = (a_in[i] & b_in[i]) | (a_in[i] & carry[i]) | (b_in[i] & carry[i]);
            assign rev_sum[i] = a_in[i] ^ b_in[i] ^ carry[i];
        end
    endgenerate

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            phase_ctrl          <= 2'b00;
            shielded_bus        <= 5'b0;
            {cout_out, sum_out} <= 5'b0;
        end else begin
            phase_ctrl <= phase_ctrl + 1'b1;

            case (phase_ctrl)
                2'b00: shielded_bus <= {carry[4], rev_sum} ^ 5'b10101;
                2'b01: shielded_bus <= ~{carry[4], rev_sum};
                2'b10: shielded_bus <= {carry[4], rev_sum} ^ 5'b01010;
                2'b11: shielded_bus <= {carry[4], rev_sum};
            endcase

            case (phase_ctrl)
                2'b01: {cout_out, sum_out} <= shielded_bus ^ 5'b10101;
                2'b10: {cout_out, sum_out} <= ~shielded_bus;
                2'b11: {cout_out, sum_out} <= shielded_bus ^ 5'b01010;
                2'b00: {cout_out, sum_out} <= shielded_bus;
            endcase
        end
    end
endmodule
